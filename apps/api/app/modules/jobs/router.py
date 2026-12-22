"""HTTP routes for generation jobs (§12.2), mounted under /api/v1. Thin: parse, call, respond.

Lookups are by id *and* user id: someone else's trip or job is a 404 (AUTH-04).
Progress events and the SSE stream arrive with T-120; until then, poll `GET /jobs/{id}`.
"""

from fastapi import APIRouter, status

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.jobs import service
from app.modules.jobs.queue import JobQueueDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.jobs.schemas import Job, JobAccepted
from app.modules.trips.repository import TripRepoDep

router = APIRouter(tags=["jobs"])


@router.post("/trips/{trip_id}/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate(
    trip_id: str,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    destinations: DestinationRepoDep,
    queue: JobQueueDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> JobAccepted:
    """Start planning the trip in the background (PLAN-01). Returns at once with the job id.

    409 `job_active` (details.job_id: the running job), 409 `trip_invalid`,
    409 `coverage_insufficient`, 429 `rate_limited` with `Retry-After` (PLAT-06),
    503 `service_unavailable` if the job queue is down.
    """
    job_id = await service.start_generation(
        jobs,
        trips,
        destinations,
        queue,
        limiter,
        user_id=user.id,
        trip_id=trip_id,
        limit=settings.generation_limit,
        window_s=settings.generation_window_s,
        now=clock(),
    )
    return JobAccepted(job_id=job_id)


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    queue: JobQueueDep,
    clock: ClockDep,
) -> Job:
    """A job's status, attempts, result and error (PLAT-01). 404 `job_not_found`."""
    return await service.get_job(jobs, trips, queue, user_id=user.id, job_id=job_id, now=clock())
