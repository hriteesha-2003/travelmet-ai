"""HTTP routes for generation jobs (§12.2), mounted under /api/v1. Thin: parse, call, respond.

Lookups are by id *and* user id: someone else's trip or job is a 404 (AUTH-04).
Progress: stream `GET /jobs/{id}/events` (SSE), or poll `GET /jobs/{id}?after=N`.
"""

from typing import Annotated

from fastapi import APIRouter, Header, Query, status
from fastapi.responses import StreamingResponse

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.ownership import not_found
from app.core.rate_limit import RateLimiterDep
from app.llm.calls import CallLogDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.jobs import service
from app.modules.jobs.events import EventStoreDep
from app.modules.jobs.queue import JobQueueDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.jobs.schemas import Job, JobAccepted, JobLlmCalls, RegenerateRequest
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
    events: EventStoreDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> JobAccepted:
    """Start planning the trip in the background (PLAN-01). Returns at once with the job id.

    409 `job_active` (details.job_id: the running job), 409 `trip_invalid`,
    409 `coverage_insufficient`, 429 `rate_limited` with `Retry-After` (PLAT-06, or the
    server's daily cap), 503 `generation_off` when planning is switched off (§20.1),
    503 `service_unavailable` if the job queue is down.
    """
    job_id = await service.start_generation(
        jobs,
        trips,
        destinations,
        queue,
        limiter,
        events,
        user_id=user.id,
        role=user.role,
        trip_id=trip_id,
        limit=settings.generation_limit,
        window_s=settings.generation_window_s,
        now=clock(),
        daily_cap=settings.llm_daily_generation_cap,
        live_demo=settings.demo_live_generation,
        max_days=settings.max_trip_days,
    )
    return JobAccepted(job_id=job_id)


@router.post("/trips/{trip_id}/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate(
    trip_id: str,
    body: RegenerateRequest,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    destinations: DestinationRepoDep,
    queue: JobQueueDep,
    limiter: RateLimiterDep,
    events: EventStoreDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> JobAccepted:
    """Plan the trip again (PLAN-09), keeping pinned stops. `scope: "day"` re-plans day
    `target` of the current version and keeps every other day as it is (T-205).
    `scope: "trip"` re-plans every day for a `modifier`: `cheaper`, `more_relaxed` or
    `more_attractions` (T-206). The result is a new version for review (§11.3).
    The same limits and errors as `/generate`, plus 409 `no_plan_yet`, 422
    `invalid_day` and 403 `demo_read_only`.
    """
    job_id = await service.start_regeneration(
        jobs,
        trips,
        destinations,
        queue,
        limiter,
        events,
        user_id=user.id,
        role=user.role,
        trip_id=trip_id,
        day=body.target,
        modifier=body.modifier,
        limit=settings.generation_limit,
        window_s=settings.generation_window_s,
        now=clock(),
        daily_cap=settings.llm_daily_generation_cap,
    )
    return JobAccepted(job_id=job_id)


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    events: EventStoreDep,
    queue: JobQueueDep,
    clock: ClockDep,
    after: Annotated[int, Query(ge=0, description="Only events with a higher seq")] = 0,
) -> Job:
    """A job's status, attempts, result and error (PLAT-01), with its progress events.

    The polling fallback for the event stream (§13.1): every 3 s, pass the last seq you
    have as `after`. 404 `job_not_found`.
    """
    return await service.get_job(
        jobs, trips, events, queue, user_id=user.id, job_id=job_id, after=after, now=clock()
    )


@router.post("/jobs/{job_id}/cancel", status_code=status.HTTP_202_ACCEPTED)
async def cancel_job(
    job_id: str,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    events: EventStoreDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Job:
    """Stop planning (PLAN-10). A queued job ends `cancelled` at once; a running one
    stops at the next node boundary (`cancel_requested: true` until then) and ends
    with the event `job.cancelled`. A job that already ended comes back unchanged.
    404 `job_not_found`, 409 `job_not_cancellable`, 403 `demo_read_only`."""
    return await service.cancel_job(
        jobs,
        trips,
        events,
        user_id=user.id,
        role=user.role,
        job_id=job_id,
        now=clock(),
        live_demo=settings.demo_live_generation,
    )


@router.get("/jobs/{job_id}/llm-calls")
async def get_llm_calls(
    job_id: str, user: CurrentUserDep, jobs: JobRepoDep, log: CallLogDep
) -> JobLlmCalls:
    """A job's model calls, oldest first, with their tokens, latency and outcome, and
    the totals (PLAT-04). Tokens are what the provider reported; never the prompt or
    the answer. 404 `job_not_found`."""
    return await service.llm_calls(jobs, log, user_id=user.id, job_id=job_id)


def _resume_from(last_event_id: str | None) -> int:
    """Last-Event-ID as a seq; anything unreadable means "from the start"."""
    try:
        return max(0, int((last_event_id or "0").strip()))
    except ValueError:
        return 0


@router.get(
    "/jobs/{job_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Server-sent events: `id` is the seq, `event` the type, "
            "`data` a JobEvent as JSON. Ends after a terminal event.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def job_events(
    job_id: str,
    user: CurrentUserDep,
    jobs: JobRepoDep,
    trips: TripRepoDep,
    events: EventStoreDep,
    queue: JobQueueDep,
    settings: SettingsDep,
    clock: ClockDep,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    """Stream a job's progress (PLAN-07, PLAT-02). Replays the events after
    `Last-Event-ID`, then sends new ones as they happen, so a reconnect resumes with no
    gap and no duplicate. Needs the bearer token like every route, so browsers read it
    with fetch() rather than EventSource. 404 `job_not_found`.
    """
    if await jobs.get(user_id=user.id, job_id=job_id) is None:
        raise not_found("job")
    stream = service.stream_events(
        jobs,
        trips,
        events,
        queue,
        user_id=user.id,
        job_id=job_id,
        after=_resume_from(last_event_id),
        clock=clock,
        poll_s=settings.sse_poll_s,
        keepalive_s=settings.sse_keepalive_s,
        max_s=settings.job_timeout_s + 120,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # nginx: send each event at once (nginx.conf too)
        },
    )
