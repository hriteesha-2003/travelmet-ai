"""The `generate_trip` job: one planning run, start to finish (§13.1, §13.3, PLAT-01).

1. Claim the job: queued (or running, when arq re-runs it after a worker crash) →
   running, attempts + 1, event `job.started`. A job that already ended is skipped,
   never run twice.
2. Run the planning workflow within the whole-job timeout (§13.3, default 10 min).
   Its nodes report progress through `JobContext.progress` (node.* events, §13.2).
3. Record the outcome. Success: `succeeded` with the version id, trip `in_review`,
   then event `job.awaiting_review` with the version id (§13.1 step 4). Failure:
   `failed` with a §17 code and message, trip back to its earlier status, then
   event `job.failed`.

Expected failures carry their own code (`PlanningFailed`). LLM errors map to the
two codes users see: `llm_invalid_output`, or `llm_unavailable` for every transport
failure. Anything unexpected is logged with its trace and shown as `internal_error`.
Cancellation (worker shutdown) is not caught: the job stays running and arq runs it
again, which is the crash-recovery path.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.core.clock import Clock
from app.llm.base import LlmError
from app.modules.jobs.events import EventStore, JobProgress
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.service import end_job
from app.modules.trips.repository import TripRepository
from app.planning.workflow import JobContext, PlanningFailed, PlanningWorkflow

logger = logging.getLogger(__name__)

MESSAGES = {  # §17 "User sees"
    "job_timeout": "Planning took too long. Try again.",
    "llm_unavailable": "The planner is unavailable. Your trip is saved; try again.",
    "llm_invalid_output": "The planner couldn't produce a valid plan. Try again.",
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
    job = await deps.jobs.claim(user_id=user_id, job_id=job_id, now=deps.clock())
    if job is None:
        logger.info("job_skipped", extra={"job_id": job_id, "user_id": user_id})
        return {"outcome": "skipped"}

    attempt = job["attempts"]
    log = {"job_id": job_id, "user_id": user_id, "attempt": attempt}
    logger.info("job_started", extra=log)
    await deps.events.append(
        user_id=user_id,
        job_id=job_id,
        type="job.started",
        message="Planning started" if attempt == 1 else "Planning restarted after an interruption",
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
    )
    try:
        async with asyncio.timeout(deps.timeout_s):
            result = await deps.workflow.run(context)
    except TimeoutError:
        return await _fail(deps, job, "job_timeout", MESSAGES["job_timeout"])
    except PlanningFailed as failure:
        return await _fail(deps, job, failure.code, failure.message)
    except LlmError as error:
        code = "llm_invalid_output" if error.code == "llm_invalid_output" else "llm_unavailable"
        return await _fail(deps, job, code, MESSAGES[code], detail=error.code)
    except Exception:
        logger.exception("job_crashed", extra=log)
        return await _fail(deps, job, "internal_error", MESSAGES["internal_error"])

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
    logger.info("job_succeeded", extra={**log, "version_id": result.version_id})
    return {"outcome": "succeeded", "version_id": result.version_id}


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
