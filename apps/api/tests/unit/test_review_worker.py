"""T-130: the `resume_review` job's lifecycle (§13.1 step 5, PLAN-13).

The workflow is a fake here; the real graph's resume is in test_planning_review.py.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any, cast

from bson import ObjectId

from app.modules.jobs.events import EventStore
from app.modules.jobs.repository import JobRepository
from app.modules.trips.repository import TripRepository
from app.planning.state import ReviewDecision
from app.planning.workflow import JobContext, PlanningFailed, WorkflowResult
from app.workers.generation import GenerationDeps, resume_review, run_review
from app.workers.settings import WorkerSettings
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeTrips

ALICE = str(ObjectId())
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
GENERATION_JOB = str(ObjectId())


class Resumes:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.seen: list[tuple[JobContext, ReviewDecision]] = []

    async def run(self, job: JobContext) -> WorkflowResult:
        raise AssertionError("a review job never starts a plan")

    async def resume(self, job: JobContext, review: ReviewDecision) -> WorkflowResult:
        self.seen.append((job, review))
        if self.error:
            raise self.error
        await job.progress.node("started", "apply_decision", "Recording your decision")
        return WorkflowResult(version_id=review.version_id, decision=review.decision)


def setup(
    workflow: Resumes, decision: str = "approve"
) -> tuple[FakeJobs, FakeTrips, FakeEvents, str, str, GenerationDeps]:
    jobs, trips, events = FakeJobs(), FakeTrips(), FakeEvents()
    trip_id = trips.add(ALICE, status="in_review", current_version_id="v_1")
    oid = ObjectId()
    asyncio.run(
        jobs.insert(
            {
                "_id": oid,
                "user_id": ALICE,
                "trip_id": trip_id,
                "type": "resume_review",
                "status": "queued",
                "thread_id": GENERATION_JOB,
                "version_id": "v_1",
                "review": {
                    "decision": decision,
                    "note": "Looks good",
                    "acknowledged_issues": False,
                    "decided_at": NOW,
                },
                "attempts": 0,
                "error": None,
                "result": None,
                "trip_status_before": "in_review",
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
    )
    deps = GenerationDeps(
        jobs=cast(JobRepository, jobs),
        trips=cast(TripRepository, trips),
        events=cast(EventStore, events),
        workflow=workflow,
        clock=lambda: NOW,
        timeout_s=600,
    )
    return jobs, trips, events, trip_id, str(oid), deps


def run(deps: GenerationDeps, job_id: str) -> dict[str, Any]:
    result: dict[str, Any] = asyncio.run(run_review(deps, job_id=job_id, user_id=ALICE))
    return result


def test_a_review_job_resumes_the_generations_thread_with_its_decision() -> None:
    workflow = Resumes()
    jobs, _, events, trip_id, job_id, deps = setup(workflow)

    assert run(deps, job_id) == {"outcome": "succeeded", "version_id": "v_1", "decision": "approve"}

    [(context, review)] = workflow.seen
    assert (context.job_id, context.trip_id, context.thread_id) == (job_id, trip_id, GENERATION_JOB)
    assert review == ReviewDecision(
        version_id="v_1",
        decision="approve",
        note="Looks good",
        acknowledged_issues=False,
        decided_at=NOW,
        job_id=job_id,
    )
    stored = jobs.docs[job_id]
    assert stored["status"] == "succeeded"
    assert stored["result"] == {"version_id": "v_1", "decision": "approve"}
    assert [(e.type, e.message) for e in events.of(job_id)] == [
        ("job.started", "Recording your decision"),
        ("node.started", "Recording your decision"),
        ("job.succeeded", "Plan approved"),
    ]
    assert events.of(job_id)[-1].data == {"version_id": "v_1", "decision": "approve"}


def test_a_rejection_reports_its_outcome() -> None:
    _, _, events, _, job_id, deps = setup(Resumes(), decision="reject")
    run(deps, job_id)
    assert events.of(job_id)[-1].message == "Plan rejected"


def test_a_failed_review_leaves_the_plan_under_review() -> None:
    refused = PlanningFailed("version_not_reviewable", "This plan can't be reviewed now.")
    jobs, trips, events, trip_id, job_id, deps = setup(Resumes(refused))

    assert run(deps, job_id) == {"outcome": "failed", "code": "version_not_reviewable"}

    assert jobs.docs[job_id]["error"] == {
        "code": "version_not_reviewable",
        "message": "This plan can't be reviewed now.",
    }
    assert trips.docs[trip_id]["status"] == "in_review"  # the user can decide again
    assert events.types(job_id)[-1] == "job.failed"


def test_an_unexpected_error_is_internal() -> None:
    jobs, _, _, _, job_id, deps = setup(Resumes(RuntimeError("boom")))
    assert run(deps, job_id) == {"outcome": "failed", "code": "internal_error"}


def test_the_job_is_registered_with_the_worker() -> None:
    _, _, _, _, job_id, deps = setup(Resumes())
    assert resume_review in WorkerSettings.functions
    result = asyncio.run(resume_review({"generation": deps}, job_id, ALICE))
    assert result["outcome"] == "succeeded"
