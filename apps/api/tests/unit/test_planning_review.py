"""Human review through the real graph (T-130, §10.6, §11.2, PLAN-13, ITIN-02, ITIN-03).

The T-130 check: approve and reject both resume correctly, and approving a
`needs_review` plan needs the acknowledgement. The generation run pauses at
`human_review`; a `resume_review` job resumes the same thread with the decision, and
`apply_decision` changes the version and the trip. The API's own rules are in
tests/unit/test_review_api.py, the job's lifecycle in test_review_worker.py.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.planning.checkpointer import state_serializer
from app.planning.graph import GraphWorkflow, build_graph, waiting_for_review
from app.planning.nodes.review import APPLY_NODE, REVIEW_NODE
from app.planning.state import Outcome, ReviewDecision
from app.planning.workflow import JobContext, PlanningFailed, WorkflowResult
from tests.unit.planning_fakes import FakePlaces, World, enough_places, places_result

DECIDED = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)


def memory() -> InMemorySaver:
    return InMemorySaver(serde=state_serializer())


def generate(world: World, saver: InMemorySaver) -> str:
    result = asyncio.run(GraphWorkflow(world.services(), saver).run(world.job()))
    return result.version_id


def decision(
    world: World, version_id: str, choice: str, *, ack: bool = False, job_id: str = "rev-1"
) -> tuple[JobContext, ReviewDecision]:
    job = JobContext(
        job_id=job_id,
        user_id=world.trip["user_id"],
        trip_id=str(world.trip["_id"]),
        thread_id=world.thread_id,  # the generation's thread
        worker_try=1,
        progress=world.progress,
    )
    review = ReviewDecision(
        version_id=version_id,
        decision=choice,  # type: ignore[arg-type]
        note=None,
        acknowledged_issues=ack,
        decided_at=DECIDED,
        job_id=job_id,
    )
    return job, review


def resume(
    world: World, saver: InMemorySaver, job: JobContext, review: ReviewDecision
) -> WorkflowResult:
    return asyncio.run(GraphWorkflow(world.services(), saver).resume(job, review))


def snapshot(world: World, saver: InMemorySaver) -> object:
    config: RunnableConfig = {"configurable": {"thread_id": world.thread_id}}
    return asyncio.run(build_graph().compile(checkpointer=saver).aget_state(config))


def kinds(world: World, node: str) -> list[tuple[str, str]]:
    return [(e.event, e.message) for e in world.progress.of(node)]


def closed_on_saturdays() -> World:
    """Every sight closes at weekends; day 3 is a Saturday: saved as needs_review."""
    weekdays = [
        p.model_copy(update={"tags": {**p.tags, "opening_hours": "Mo-Fr 09:00-18:00"}})
        if p.category == "attraction"
        else p
        for p in enough_places()
    ]
    return World(places=FakePlaces(places_result(weekdays)))


# --- The run pauses for review ------------------------------------------------------------


def test_a_generation_run_pauses_at_human_review() -> None:
    world, saver = World(), memory()
    version_id = generate(world, saver)

    paused = snapshot(world, saver)
    assert waiting_for_review(paused)  # type: ignore[arg-type]
    assert paused.tasks[0].interrupts[0].value == {  # type: ignore[attr-defined]
        "version_id": version_id,
        "status": "proposed",
    }
    version = world.versions.by_id(version_id)
    assert version.status == "proposed" and version.review is None
    assert world.progress.of(REVIEW_NODE) == [] and world.progress.of(APPLY_NODE) == []


# --- The T-130 check: approve and reject both resume correctly ----------------------------


def test_approve_resumes_the_run_and_approves_the_plan() -> None:
    world, saver = World(), memory()
    version_id = generate(world, saver)
    job, review = decision(world, version_id, "approve")

    result = resume(world, saver, job, review)

    assert result == WorkflowResult(version_id=version_id, decision="approve")
    version = world.versions.by_id(version_id)
    assert version.status == "approved"
    assert version.review is not None
    assert (version.review.decision, version.review.job_id, version.review.decided_at) == (
        "approve",
        "rev-1",
        DECIDED,
    )
    assert version.review.thread_expired is False
    assert world.trip["status"] == "approved"
    assert world.trip["approved_version_id"] == version_id
    finished = snapshot(world, saver)
    assert finished.next == ()  # type: ignore[attr-defined]
    assert finished.values["outcome"] == Outcome(  # type: ignore[attr-defined]
        version_status="approved", trip_status="approved"
    )
    assert kinds(world, APPLY_NODE) == [
        ("started", "Recording your decision"),
        ("completed", "Plan approved"),
    ]
    assert len(world.planner.requests) == 1  # nothing before the review ran again


def test_reject_resumes_the_run_and_rejects_the_plan() -> None:
    world, saver = World(), memory()
    version_id = generate(world, saver)
    job, review = decision(world, version_id, "reject")

    result = resume(world, saver, job, review)

    assert result == WorkflowResult(version_id=version_id, decision="reject")
    version = world.versions.by_id(version_id)
    assert version.status == "rejected"
    assert version.review is not None and version.review.decision == "reject"
    # No plan stands: the trip is a draft again, ready to plan.
    assert (world.trip["status"], world.trip["approved_version_id"]) == ("draft", None)
    assert kinds(world, APPLY_NODE)[-1] == ("completed", "Plan rejected")


def second_generation(first: World) -> World:
    """A later generation job for the same trip, on its own thread."""
    world = World(versions=first.versions, trip=first.trip, job_id="6b2a6f81c31166ece3d7cf99")
    world.thread_id = "job-thread-2"
    return world


def test_approving_a_newer_plan_supersedes_the_approved_one() -> None:
    first, saver = World(), memory()
    v1 = generate(first, saver)
    resume(first, saver, *decision(first, v1, "approve", job_id="rev-1"))
    second = second_generation(first)
    v2 = generate(second, saver)

    resume(second, saver, *decision(second, v2, "approve", job_id="rev-2"))

    assert first.versions.by_id(v1).status == "superseded"
    assert first.versions.by_id(v2).status == "approved"
    assert first.trip["approved_version_id"] == v2


def test_rejecting_a_newer_plan_keeps_the_approved_one() -> None:
    first, saver = World(), memory()
    v1 = generate(first, saver)
    resume(first, saver, *decision(first, v1, "approve", job_id="rev-1"))
    second = second_generation(first)
    v2 = generate(second, saver)

    resume(second, saver, *decision(second, v2, "reject", job_id="rev-2"))

    assert first.versions.by_id(v1).status == "approved"
    assert first.versions.by_id(v2).status == "rejected"
    assert (first.trip["status"], first.trip["approved_version_id"]) == ("approved", v1)


# --- needs_review needs the acknowledgement (ITIN-03) ----------------------------------


def test_a_needs_review_plan_is_approved_only_with_the_acknowledgement() -> None:
    """The API refuses first (test_review_api.py); the worker checks again."""
    world, saver = closed_on_saturdays(), memory()
    version_id = generate(world, saver)
    assert world.versions.by_id(version_id).status == "needs_review"

    with pytest.raises(PlanningFailed) as refused:
        resume(world, saver, *decision(world, version_id, "approve", job_id="rev-1"))
    assert refused.value.code == "version_not_reviewable"
    assert world.versions.by_id(version_id).status == "needs_review"
    assert world.trip["status"] != "approved"

    # The user ticks "I understand these issues" and approves again (a new job): its
    # decision replaces the one the failed job left in the thread.
    result = resume(world, saver, *decision(world, version_id, "approve", ack=True, job_id="rev-2"))

    assert result.decision == "approve"
    version = world.versions.by_id(version_id)
    assert version.status == "approved"
    assert version.review is not None
    assert (version.review.acknowledged_issues, version.review.job_id) == (True, "rev-2")


def test_a_needs_review_plan_can_be_rejected_without_it() -> None:
    world, saver = closed_on_saturdays(), memory()
    version_id = generate(world, saver)

    resume(world, saver, *decision(world, version_id, "reject"))

    assert world.versions.by_id(version_id).status == "rejected"


# --- Retries and expiry ---------------------------------------------------------------------


def test_a_resume_job_run_again_changes_nothing() -> None:
    world, saver = World(), memory()
    version_id = generate(world, saver)
    job, review = decision(world, version_id, "approve")
    first = resume(world, saver, job, review)
    events = len(world.progress.events)
    stamped = world.versions.by_id(version_id).updated_at

    again = resume(world, saver, job, review)  # arq runs the job again

    assert again == first
    assert len(world.progress.events) == events
    assert world.versions.by_id(version_id).updated_at == stamped


def test_a_crash_while_applying_is_finished_by_the_retry() -> None:
    world, saver = World(), memory()
    version_id = generate(world, saver)
    job, review = decision(world, version_id, "approve")
    world.versions.fail_decide = True  # MongoDB drops out mid-step

    with pytest.raises(RuntimeError):
        resume(world, saver, job, review)
    assert snapshot(world, saver).next == (APPLY_NODE,)  # type: ignore[attr-defined]
    assert world.versions.by_id(version_id).status == "proposed"

    assert resume(world, saver, job, review).decision == "approve"
    assert world.versions.by_id(version_id).status == "approved"


def test_after_the_checkpoints_expire_the_decision_is_applied_directly() -> None:
    """§10.6: approving after 30 days still works, and records that the thread expired."""
    world = World()
    version_id = generate(world, memory())
    expired = memory()  # the thread's checkpoints are gone

    result = resume(world, expired, *decision(world, version_id, "approve"))

    assert result == WorkflowResult(version_id=version_id, decision="approve")
    version = world.versions.by_id(version_id)
    assert version.status == "approved"
    assert version.review is not None and version.review.thread_expired is True
    assert world.trip["approved_version_id"] == version_id


def test_a_decision_for_another_version_is_refused() -> None:
    world, saver = World(), memory()
    generate(world, saver)
    job, review = decision(world, "6b2a6f81c31166ece3d70000", "approve")  # not this run's

    with pytest.raises(PlanningFailed) as refused:
        resume(world, saver, job, review)

    assert refused.value.code == "version_not_reviewable"
