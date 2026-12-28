"""The `generate_trip` job: one planning run, start to finish (§13.1, §13.3, PLAT-01),
and the `resume_review` job that applies the user's decision to it (T-130).

1. Claim the job: queued (or running, when arq re-runs it after a worker crash) →
   running, attempts + 1, event `job.started`. A job that already ended is skipped,
   never run twice.
2. Run the planning workflow within the whole-job timeout (§13.3, default 10 min).
   Its nodes report progress through `JobContext.progress` (node.* events, §13.2).
3. Record the outcome. Success: `succeeded` with the version id, trip `in_review`,
   then event `job.awaiting_review` with the version id (§13.1 step 4). Failure:
   `failed` with a §17 code and message, trip back to its earlier status, then
   event `job.failed`.

`resume_review` follows the same steps: it resumes the generation's thread with the
decision (the graph's `apply_decision` changes the version and the trip), then writes
`job.succeeded` with the outcome. If it fails, the version stays under review and the
user can decide again.

Expected failures carry their own code (`PlanningFailed`). LLM errors map to the
two codes users see: `llm_invalid_output`, or `llm_unavailable` for every transport
failure. Anything unexpected is logged with its trace and shown as `internal_error`.
A user's cancel (T-208, §13.4) is a flag the workflow reads between nodes: it raises
`PlanningCancelled`, and the job ends `cancelled` with `job.cancelled` and the trip
back where it was. Asyncio cancellation (worker shutdown) is not caught: the job stays
running and arq runs it again, which is the crash-recovery path.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.core.clock import Clock
from app.llm.base import LlmError
from app.modules.jobs.events import EventStore, JobProgress
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.service import CANCELLED, end_job
from app.modules.trips.repository import TripRepository
from app.planning.state import ReviewDecision
from app.planning.workflow import (
    LLM_FAILURES,
    JobContext,
    PlanningCancelled,
    PlanningFailed,
    PlanningWorkflow,
    Regenerate,
    WorkflowResult,
    llm_failure_code,
)

logger = logging.getLogger(__name__)

PLANNING_STARTED = ("Planning started", "Planning restarted after an interruption")
REVIEW_STARTED = ("Recording your decision", "Recording your decision after an interruption")
OUTCOME = {"approve": "Plan approved", "reject": "Plan rejected"}
MESSAGES = {  # §17 "User sees"
    "job_timeout": "Planning took too long. Try again.",
    **LLM_FAILURES,
    "internal_error": "Something went wrong while planning. Try again.",
}


@dataclass(frozen=True)
class GenerationDeps:
    jobs: JobRepository
    trips: TripRepository
    events: EventStore
    workflow: PlanningWorkflow
    clock: Clock
    timeout_s: float


async def generate_trip(ctx: dict[str, Any], job_id: str, user_id: str) -> dict[str, Any]:
    """arq entry point. Dependencies are built once per worker, in `startup`."""
    deps: GenerationDeps = ctx["generation"]
    return await run_generation(deps, job_id=job_id, user_id=user_id)


async def run_generation(deps: GenerationDeps, *, job_id: str, user_id: str) -> dict[str, Any]:
    started = await _start(deps, job_id, user_id, PLANNING_STARTED)
    if started is None:
        return {"outcome": "skipped"}
    job, context = started
    result = await _attempt(deps, job, lambda: deps.workflow.run(context))
    if not isinstance(result, WorkflowResult):
        return result

    now = deps.clock()
    finished = await deps.jobs.finish(
        user_id=user_id,
        job_id=job_id,
        status="succeeded",
        result={"version_id": result.version_id},
        now=now,
    )
    if finished:  # else it already ended (lost, cancelled) and has its terminal event
        await deps.trips.set_status(
            user_id=user_id, trip_id=job["trip_id"], status="in_review", only_if="planning", now=now
        )
        await deps.events.append(
            user_id=user_id,
            job_id=job_id,
            type="job.awaiting_review",
            message="Your plan is ready to review",
            data={"version_id": result.version_id},
            now=now,
        )
    log = {"job_id": job_id, "user_id": user_id, "attempt": job["attempts"]}
    logger.info("job_succeeded", extra={**log, "version_id": result.version_id})
    return {"outcome": "succeeded", "version_id": result.version_id}


async def resume_review(ctx: dict[str, Any], job_id: str, user_id: str) -> dict[str, Any]:
    """arq entry point for a `resume_review` job (§13.1 step 5, T-130)."""
    deps: GenerationDeps = ctx["generation"]
    return await run_review(deps, job_id=job_id, user_id=user_id)


async def run_review(deps: GenerationDeps, *, job_id: str, user_id: str) -> dict[str, Any]:
    """Resume the generation's thread with the decision the job carries; then
    `job.succeeded` with the outcome. A failure leaves the version under review."""
    started = await _start(deps, job_id, user_id, REVIEW_STARTED)
    if started is None:
        return {"outcome": "skipped"}
    job, context = started
    review = ReviewDecision(version_id=job["version_id"], job_id=job_id, **job["review"])
    result = await _attempt(deps, job, lambda: deps.workflow.resume(context, review))
    if not isinstance(result, WorkflowResult):
        return result

    now = deps.clock()
    decision = result.decision or review.decision
    finished = await deps.jobs.finish(
        user_id=user_id,
        job_id=job_id,
        status="succeeded",
        result={"version_id": result.version_id, "decision": decision},
        now=now,
    )
    if finished:
        await deps.events.append(
            user_id=user_id,
            job_id=job_id,
            type="job.succeeded",
            message=OUTCOME[decision],
            data={"version_id": result.version_id, "decision": decision},
            now=now,
        )
    logger.info("review_applied", extra={"job_id": job_id, "decision": decision})
    return {"outcome": "succeeded", "version_id": result.version_id, "decision": decision}


async def _start(
    deps: GenerationDeps, job_id: str, user_id: str, messages: tuple[str, str]
) -> tuple[dict[str, Any], JobContext] | None:
    """Claim the job and write `job.started`; None if it already ended."""
    job = await deps.jobs.claim(user_id=user_id, job_id=job_id, now=deps.clock())
    if job is None:
        logger.info("job_skipped", extra={"job_id": job_id, "user_id": user_id})
        return None
    attempt = job["attempts"]
    logger.info("job_started", extra={"job_id": job_id, "user_id": user_id, "attempt": attempt})
    first, again = messages
    await deps.events.append(
        user_id=user_id,
        job_id=job_id,
        type="job.started",
        message=first if attempt == 1 else again,
        data={"attempt": attempt},
        now=deps.clock(),
    )
    context = JobContext(
        job_id=job_id,
        user_id=user_id,
        trip_id=job["trip_id"],
        thread_id=job["thread_id"],
        worker_try=attempt,
        progress=JobProgress(deps.events, user_id=user_id, job_id=job_id, clock=deps.clock),
        regenerate=regenerate_of(job),
        stop_requested=lambda: deps.jobs.cancel_requested(user_id=user_id, job_id=job_id),
    )
    return job, context


def regenerate_of(job: dict[str, Any]) -> Regenerate | None:
    spec = job.get("regenerate") if job.get("type") == "regenerate" else None
    if not spec:
        return None
    days = spec.get("days")
    return Regenerate(
        version_id=spec["version_id"],
        day=spec.get("day"),
        modifier=spec.get("modifier"),
        days=tuple(days) if days else None,
        note=spec.get("note"),
    )


async def _attempt(
    deps: GenerationDeps,
    job: dict[str, Any],
    work: Callable[[], Awaitable[WorkflowResult]],
) -> WorkflowResult | dict[str, Any]:
    """The workflow's result, or the failure recorded (§17 codes and messages)."""
    log = {"job_id": str(job["_id"]), "user_id": job["user_id"], "attempt": job["attempts"]}
    try:
        async with asyncio.timeout(deps.timeout_s):
            return await work()
    except TimeoutError:
        return await _fail(deps, job, "job_timeout", MESSAGES["job_timeout"])
    except PlanningCancelled:
        await end_job(
            deps.jobs, deps.trips, deps.events, job, error=CANCELLED, now=deps.clock(),
            status="cancelled",
        )  # fmt: skip
        logger.info("job_cancelled", extra=log)
        return {"outcome": "cancelled"}
    except PlanningFailed as failure:
        return await _fail(deps, job, failure.code, failure.message)
    except LlmError as error:
        code = llm_failure_code(error.code)
        return await _fail(deps, job, code, MESSAGES[code], detail=error.code)
    except Exception:
        logger.exception("job_crashed", extra=log)
        return await _fail(deps, job, "internal_error", MESSAGES["internal_error"])


async def _fail(
    deps: GenerationDeps,
    job: dict[str, Any],
    code: str,
    message: str,
    *,
    detail: str | None = None,
) -> dict[str, Any]:
    await end_job(
        deps.jobs,
        deps.trips,
        deps.events,
        job,
        error={"code": code, "message": message},
        now=deps.clock(),
    )
    ids = {"job_id": str(job["_id"]), "user_id": job["user_id"]}
    logger.info("job_failed", extra={**ids, "code": code, "detail": detail})
    return {"outcome": "failed", "code": code}
