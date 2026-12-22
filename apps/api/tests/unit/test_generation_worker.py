"""T-119: the `generate_trip` job's lifecycle (§13.1, §13.3, §17, PLAT-01)."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from bson import ObjectId

from app.core.config import get_settings
from app.llm.base import LlmError, LlmErrorCode
from app.modules.jobs.repository import JobRepository
from app.modules.trips.repository import TripRepository
from app.planning.workflow import (
    JobContext,
    PlannerNotReady,
    PlanningFailed,
    PlanningWorkflow,
    WorkflowResult,
)
from app.workers.generation import GenerationDeps, generate_trip, run_generation
from app.workers.settings import WorkerSettings
from tests.unit.job_fakes import FakeJobs, FakeTrips

ALICE = str(ObjectId())
NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


class Succeeds:
    def __init__(self) -> None:
        self.seen: list[JobContext] = []

    async def run(self, job: JobContext) -> WorkflowResult:
        self.seen.append(job)
        return WorkflowResult(version_id="v_1")


class Raises:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def run(self, job: JobContext) -> WorkflowResult:
        raise self.error


class Slow:
    async def run(self, job: JobContext) -> WorkflowResult:
        await asyncio.sleep(5)
        return WorkflowResult(version_id="never")


def setup(
    workflow: PlanningWorkflow, *, timeout_s: float = 600, trip_status: str = "draft", **trip: Any
) -> tuple[FakeJobs, FakeTrips, str, str, GenerationDeps]:
    jobs, trips = FakeJobs(), FakeTrips()
    trip_id = trips.add(ALICE, status="planning", **trip)
    oid = ObjectId()
    asyncio.run(
        jobs.insert(
            {
                "_id": oid,
                "user_id": ALICE,
                "trip_id": trip_id,
                "type": "generate",
                "status": "queued",
                "thread_id": str(oid),
                "attempts": 0,
                "error": None,
                "result": None,
                "trip_status_before": trip_status,
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
    )
    deps = GenerationDeps(  # the fakes stand in for the MongoDB repositories
        jobs=cast(JobRepository, jobs),
        trips=cast(TripRepository, trips),
        workflow=workflow,
        clock=lambda: NOW,
        timeout_s=timeout_s,
    )
    return jobs, trips, trip_id, str(oid), deps


def run(deps: GenerationDeps, job_id: str) -> dict[str, Any]:
    result: dict[str, Any] = asyncio.run(run_generation(deps, job_id=job_id, user_id=ALICE))
    return result


def test_success_saves_the_version_and_puts_the_trip_in_review() -> None:
    workflow = Succeeds()
    jobs, trips, trip_id, job_id, deps = setup(workflow)
    assert run(deps, job_id) == {"outcome": "succeeded", "version_id": "v_1"}

    stored = jobs.docs[job_id]
    assert (stored["status"], stored["attempts"]) == ("succeeded", 1)
    assert stored["result"] == {"version_id": "v_1"} and stored["error"] is None
    assert stored["started_at"] == NOW and stored["finished_at"] == NOW
    assert trips.docs[trip_id]["status"] == "in_review"  # §11.2: a saved version → in_review
    [context] = workflow.seen
    assert context == JobContext(job_id, ALICE, trip_id, thread_id=job_id, worker_try=1)


def test_an_expected_failure_keeps_its_code_and_restores_the_trip() -> None:
    failure = PlanningFailed("places_unavailable", "Place data is unavailable right now.")
    jobs, trips, trip_id, job_id, deps = setup(Raises(failure))
    assert run(deps, job_id) == {"outcome": "failed", "code": "places_unavailable"}
    assert jobs.docs[job_id]["error"] == {
        "code": "places_unavailable",
        "message": "Place data is unavailable right now.",
    }
    assert trips.docs[trip_id]["status"] == "draft"


def test_a_failure_returns_a_reviewed_trip_to_review() -> None:
    jobs, trips, trip_id, job_id, deps = setup(
        Raises(PlanningFailed("x", "y")), trip_status="in_review", current_version_id="v_0"
    )
    run(deps, job_id)
    assert trips.docs[trip_id]["status"] == "in_review"


@pytest.mark.parametrize(
    ("llm_code", "job_code"),
    [
        ("llm_timeout", "llm_unavailable"),
        ("llm_unavailable", "llm_unavailable"),
        ("llm_rate_limited", "llm_unavailable"),
        ("llm_bad_request", "llm_unavailable"),
        ("llm_bad_response", "llm_unavailable"),
        ("llm_invalid_output", "llm_invalid_output"),
    ],
)
def test_llm_errors_become_the_two_codes_users_see(llm_code: LlmErrorCode, job_code: str) -> None:
    jobs, _, _, job_id, deps = setup(Raises(LlmError(llm_code, "detail", "ollama")))
    run(deps, job_id)
    assert jobs.docs[job_id]["error"]["code"] == job_code


def test_the_whole_job_timeout_fails_it_as_job_timeout() -> None:
    jobs, trips, trip_id, job_id, deps = setup(Slow(), timeout_s=0.05)
    assert run(deps, job_id) == {"outcome": "failed", "code": "job_timeout"}
    assert jobs.docs[job_id]["error"]["message"] == "Planning took too long. Try again."
    assert trips.docs[trip_id]["status"] == "draft"


def test_a_bug_is_logged_but_never_shown(caplog: pytest.LogCaptureFixture) -> None:
    jobs, _, _, job_id, deps = setup(Raises(RuntimeError("mongo password is hunter2")))
    with caplog.at_level(logging.INFO):
        run(deps, job_id)
    error = jobs.docs[job_id]["error"]
    assert error["code"] == "internal_error" and "hunter2" not in error["message"]
    assert any(r.getMessage() == "job_crashed" and r.exc_info for r in caplog.records)


def test_a_finished_job_is_never_run_again() -> None:
    workflow = Succeeds()
    jobs, _, _, job_id, deps = setup(workflow)
    jobs.docs[job_id]["status"] = "failed"
    assert run(deps, job_id) == {"outcome": "skipped"}
    assert workflow.seen == []


def test_after_a_worker_crash_the_rerun_counts_a_second_attempt() -> None:
    workflow = Succeeds()
    jobs, _, _, job_id, deps = setup(workflow)
    jobs.docs[job_id].update(status="running", attempts=1)  # the first worker died mid-run
    run(deps, job_id)
    assert jobs.docs[job_id]["attempts"] == 2 and workflow.seen[0].worker_try == 2


def test_a_job_settled_as_lost_meanwhile_does_not_move_the_trip() -> None:
    class SettledMeanwhile:
        async def run(self, job: JobContext) -> WorkflowResult:
            jobs.docs[job.job_id]["status"] = "failed"  # the API marked it job_lost
            trips.docs[job.trip_id]["status"] = "draft"
            return WorkflowResult(version_id="late")

    jobs, trips, trip_id, job_id, deps = setup(SettledMeanwhile())
    run(deps, job_id)
    assert jobs.docs[job_id]["status"] == "failed"
    assert trips.docs[trip_id]["status"] == "draft"


def test_until_the_graph_exists_jobs_fail_honestly() -> None:
    jobs, _, _, job_id, deps = setup(PlannerNotReady())
    assert run(deps, job_id) == {"outcome": "failed", "code": "planner_not_ready"}


def test_the_arq_entry_point_uses_the_worker_dependencies() -> None:
    jobs, _, _, job_id, deps = setup(Succeeds())
    result = asyncio.run(generate_trip({"generation": deps}, job_id, ALICE))
    assert result["outcome"] == "succeeded"


def test_worker_registration_and_limits() -> None:
    assert generate_trip in WorkerSettings.functions
    assert WorkerSettings.max_tries == 2  # one re-run after a crash (§13.3)
    assert WorkerSettings.job_timeout > get_settings().job_timeout_s  # a backstop only
