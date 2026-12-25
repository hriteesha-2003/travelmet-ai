"""Starting and reading generation jobs (§13.1, PLAN-01, PLAT-01, PLAT-06).

`POST /trips/{id}/generate`, in order:

1. The trip must be yours (404 `trip_not_found`) and still ahead: a trip whose start
   date has passed can't be planned (409 `trip_invalid`).
2. Its coverage tier must allow planning (409 `coverage_insufficient`, §8.7).
3. No job may be active for it (409 `job_active`, with the job's id so the UI can
   follow it, §13.4). A job lost to a crash doesn't count: see `settle_if_lost`.
4. Planning must be on for this server (503 `generation_off` when
   LLM_DAILY_GENERATION_CAP is 0, §20.1), the user under the generation limit, and the
   server under its daily cap (429 `rate_limited` with `Retry-After`, K11). Only
   accepted requests count; a refusal after this point gives the slots back.
5. The job is saved `queued`, the trip set to `planning` (§11.2), event `job.queued`
   written, and the job queued. If the queue is down, the job fails at once (event
   `job.failed`), the trip goes back, and the user gets 503 `service_unavailable`:
   never a job that no worker will run.

Progress (§13.1 step 2, PLAT-02): `GET /jobs/{id}/events` streams the job's events as
SSE, replaying those after `Last-Event-ID` first; `GET /jobs/{id}?after=N` is the
polling fallback and returns the same events. See `stream_events`.
"""

import logging
import math
import time
from collections.abc import AsyncGenerator
from datetime import date, datetime, timedelta
from typing import Any, Literal

from bson import ObjectId

from app.core.clock import Clock
from app.core.db import Document
from app.core.errors import AppError, DependencyDown, service_unavailable
from app.core.ownership import not_found
from app.core.rate_limit import RateLimiter
from app.core.rate_limit import rate_limited as limit_error
from app.llm.calls import CallReader
from app.llm.metrics import summarise
from app.modules.auth.permissions import ensure_can_generate, ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.destinations import coverage
from app.modules.destinations.repository import DestinationRepository
from app.modules.jobs.events import EventStore
from app.modules.jobs.queue import JobQueue
from app.modules.jobs.repository import ActiveJobExists, JobRepository
from app.modules.jobs.schemas import (
    ACTIVE_STATES,
    TERMINAL_EVENTS,
    Job,
    JobError,
    JobEvent,
    JobLlmCalls,
    JobResult,
    JobState,
    LlmCallRead,
)
from app.modules.trips.options import P0_MAX_DAYS
from app.modules.trips.repository import TripRepository
from app.modules.trips.service import start_date_window

logger = logging.getLogger(__name__)

# A job younger than this is never called lost: it may be between "saved" and "queued".
LOST_GRACE = timedelta(seconds=60)
LOST_ERROR = {"code": "job_lost", "message": "Planning stopped unexpectedly. Try again."}
LOST_ANSWER = {"code": "job_lost", "message": "The assistant stopped unexpectedly. Ask again."}
CANCELLED = {"code": "job_cancelled", "message": "Planning cancelled"}  # §17
# Jobs a user can stop (§13.4). Applying a review decision is short, and stopping it
# part-way would leave the decision half-recorded.
CANCELLABLE = frozenset({"generate", "regenerate"})
QUEUE_DOWN_ERROR = {"code": "service_unavailable", "message": "The planner couldn't be reached."}
POLL_EVENTS_LIMIT = 500  # events returned by one GET /jobs/{id}; a plan writes about 30
STREAM_BATCH = 100
RETRY_MS = 3000  # SSE `retry:`: the browser waits 3 s before reconnecting (§13.1)
LOST_CHECK_S = 15.0  # how often an open stream asks whether its job's worker is gone


def job_active(job_id: str, job_type: str = "generate") -> AppError:
    """409 for a trip with a job under way: its id, so the UI can follow it, and its
    type, since an assistant answer (T-303) is no plan to follow."""
    message = (
        "The assistant is still answering a question about this trip. Try again in a moment."
        if job_type == "assistant"
        else "This trip is already being planned."
    )
    return AppError(409, "job_active", message, details={"job_id": job_id, "type": job_type})


def busy(job: Document | None) -> AppError:
    """`job_active` for the job found active (or for none: a race already settled)."""
    return job_active(str(job["_id"]), str(job.get("type", "generate"))) if job else job_active("")


def rate_limited(retry_after_s: int) -> AppError:
    minutes = max(1, math.ceil(retry_after_s / 60))
    return limit_error(
        retry_after_s, f"You can plan again in {minutes} minute{'s' if minutes != 1 else ''}."
    )


DAY_S = 24 * 3600
ALL_USERS_KEY = "generate:all"  # the server's daily cap, across every user (§20.3)


def generation_off() -> AppError:
    return AppError(503, "generation_off", "Planning new trips is switched off on this server.")


def daily_cap_reached(retry_after_s: int) -> AppError:
    hours = math.ceil(retry_after_s / 3600)
    wait = (
        f"{hours} hour{'s' if hours != 1 else ''}"
        if retry_after_s >= 3600
        else f"{max(1, math.ceil(retry_after_s / 60))} minutes"
    )
    return limit_error(
        retry_after_s,
        f"This server's daily planning limit is reached. You can plan again in {wait}.",
    )


def resting_status(trip: Document) -> str:
    """Where the trip goes back to when a job ends without a new version."""
    if trip["status"] != "planning":
        return str(trip["status"])
    if trip.get("approved_version_id") and trip["approved_version_id"] == trip.get(
        "current_version_id"
    ):
        return "approved"
    return "in_review" if trip.get("current_version_id") else "draft"


def to_job(doc: Document, events: list[JobEvent] | None = None) -> Job:
    error, result = doc.get("error"), doc.get("result")
    return Job(
        id=str(doc["_id"]),
        trip_id=doc["trip_id"],
        type=doc["type"],
        status=doc["status"],
        attempts=doc["attempts"],
        error=JobError(**error) if error else None,
        result=JobResult(**result) if result else None,
        created_at=doc["created_at"],
        started_at=doc.get("started_at"),
        finished_at=doc.get("finished_at"),
        updated_at=doc["updated_at"],
        cancel_requested=doc.get("cancel_requested_at") is not None,
        events=events or [],
    )


async def end_job(
    jobs: JobRepository,
    trips: TripRepository,
    events: EventStore,
    job: Document,
    *,
    error: dict[str, str],
    now: datetime,
    status: Literal["failed", "cancelled"] = "failed",
    only_from: tuple[JobState, ...] = ACTIVE_STATES,
) -> bool:
    """Fail (or cancel) an active job and put its trip back where it was, then write
    `job.failed` (`job.cancelled`): last, so whoever reads the event finds the job and
    trip already settled."""
    ended = await jobs.finish(
        user_id=job["user_id"],
        job_id=str(job["_id"]),
        status=status,
        error=error,
        now=now,
        only_from=only_from,
    )
    if ended:
        if job.get("type") != "assistant":  # an answer never changed the trip (T-303)
            await trips.set_status(
                user_id=job["user_id"],
                trip_id=job["trip_id"],
                status=job.get("trip_status_before", "draft"),
                only_if="planning",
                now=now,
            )
        await events.append(
            user_id=job["user_id"],
            job_id=str(job["_id"]),
            type="job.cancelled" if status == "cancelled" else "job.failed",
            message=error["message"],
            data={"code": error["code"]},
            now=now,
        )
    return ended


async def settle_if_lost(
    jobs: JobRepository,
    trips: TripRepository,
    events: EventStore,
    queue: JobQueue,
    job: Document | None,
    now: datetime,
) -> Document | None:
    """Return the job if it is still active; fail it as `job_lost` if no worker will
    ever finish it. If the queue can't be asked, assume the job is fine."""
    if job is None or job["status"] not in ACTIVE_STATES:
        return job
    if job["created_at"] > now - LOST_GRACE:
        return job
    try:
        if await queue.is_alive(str(job["_id"])):
            return job
    except DependencyDown:
        return job
    logger.warning("job_lost", extra={"job_id": str(job["_id"]), "user_id": job["user_id"]})
    lost = LOST_ANSWER if job.get("type") == "assistant" else LOST_ERROR
    await end_job(jobs, trips, events, job, error=lost, now=now)
    return None


async def start_generation(
    jobs: JobRepository,
    trips: TripRepository,
    destinations: DestinationRepository,
    queue: JobQueue,
    limiter: RateLimiter,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    trip_id: str,
    limit: int,
    window_s: int,
    now: datetime,
    live_demo: bool = False,
    daily_cap: int | None = None,
    regenerate: Document | None = None,
    max_days: int = P0_MAX_DAYS,
) -> str:
    ensure_can_generate(role, live_demo=live_demo)  # §16.2
    trip = await trips.get(user_id=user_id, trip_id=trip_id)
    if trip is None:
        raise not_found("trip")
    if regenerate is None and trip.get("days", 0) > max_days:
        # TRIP-10: saved while long trips were on; a plan already made can still change.
        raise AppError(
            409,
            "trip_invalid",
            f"Trips longer than {max_days} days can't be planned right now. "
            f"Shorten it to {max_days} days or fewer.",
        )
    earliest, _ = start_date_window(now, trip["destination"]["tz"])
    if date.fromisoformat(trip["start_date"]) < earliest:
        raise AppError(
            409,
            "trip_invalid",
            "This trip's start date has passed, so it can't be planned. "
            "Create a new trip with new dates.",
        )
    tier = trip["destination"]["tier"]
    if not coverage.RULES[tier].can_generate:
        coverage.ensure_can_generate(tier, await coverage.supported(destinations))

    active = await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)
    active = await settle_if_lost(jobs, trips, events, queue, active, now)
    if active is not None:
        raise busy(active)

    if daily_cap == 0:
        raise generation_off()

    rate_key = f"generate:{user_id}"
    try:
        decision = await limiter.hit(rate_key, limit=limit, window_s=window_s, now=now)
    except DependencyDown:
        raise service_unavailable() from None
    if not decision.allowed:
        raise rate_limited(decision.retry_after_s)
    taken = [(rate_key, decision.token or "")]

    async def give_back() -> None:
        for key, token in taken:
            await limiter.release(key, token)

    if daily_cap is not None:
        try:
            whole = await limiter.hit(ALL_USERS_KEY, limit=daily_cap, window_s=DAY_S, now=now)
        except DependencyDown:
            await give_back()
            raise service_unavailable() from None
        if not whole.allowed:
            await give_back()
            raise daily_cap_reached(whole.retry_after_s)
        taken.append((ALL_USERS_KEY, whole.token or ""))

    oid = ObjectId()
    job_id = str(oid)
    doc: dict[str, Any] = {
        "_id": oid,
        "user_id": user_id,
        "trip_id": trip_id,
        "type": "regenerate" if regenerate else "generate",
        **({"regenerate": regenerate} if regenerate else {}),
        "status": "queued",
        "thread_id": job_id,  # one LangGraph checkpoint thread per generation run (§10.6)
        "attempts": 0,
        "error": None,
        "result": None,
        "trip_status_before": resting_status(trip),
        "created_at": now,
        "updated_at": now,
    }
    try:
        await jobs.insert(doc)
    except ActiveJobExists:  # another request for this trip won the race
        await give_back()
        raise busy(await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)) from None
    await trips.set_status(user_id=user_id, trip_id=trip_id, status="planning", now=now)
    # Before enqueueing, so it is always seq 1: a quick worker can't write job.started first.
    await events.append(
        user_id=user_id, job_id=job_id, type="job.queued", message="Queued for planning", now=now
    )

    try:
        await queue.enqueue_generation(job_id=job_id, user_id=user_id)
    except DependencyDown:
        logger.warning("job_queue_unreachable", extra={"job_id": job_id, "user_id": user_id})
        await end_job(jobs, trips, events, doc, error=QUEUE_DOWN_ERROR, now=now)
        await give_back()
        raise service_unavailable() from None
    return job_id


async def start_regeneration(
    jobs: JobRepository,
    trips: TripRepository,
    destinations: DestinationRepository,
    queue: JobQueue,
    limiter: RateLimiter,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    trip_id: str,
    day: int | None,
    limit: int,
    window_s: int,
    now: datetime,
    modifier: str | None = None,
    daily_cap: int | None = None,
    days: list[int] | None = None,
    note: str | None = None,
) -> str:
    """PLAN-09: plan one day of the trip's current version again (T-205), or the whole
    trip with a modifier (T-206), keeping pins. PLAN-17 (T-212): some `days` again with
    the traveller's `note`, from "request changes". A generation job with what to
    change, under the same limits; the demo can't (§16.2). 409 `no_plan_yet` without a
    version, 422 `invalid_day`."""
    ensure_can_write(role)
    trip = await trips.get(user_id=user_id, trip_id=trip_id)
    if trip is None:
        raise not_found("trip")
    version_id = trip.get("current_version_id")
    if not version_id:
        raise AppError(409, "no_plan_yet", "This trip has no plan to change yet.")
    asked = [day] if day is not None else days or []
    if any(not 1 <= d <= trip["days"] for d in asked) or len(set(asked)) != len(asked):
        raise AppError(422, "invalid_day", "That day isn't in this trip.")
    return await start_generation(
        jobs,
        trips,
        destinations,
        queue,
        limiter,
        events,
        user_id=user_id,
        role=role,
        trip_id=trip_id,
        limit=limit,
        window_s=window_s,
        now=now,
        daily_cap=daily_cap,
        regenerate={
            "version_id": version_id,
            "day": day,
            "modifier": modifier,
            **({"days": sorted(days)} if days else {}),
            **({"note": note} if note else {}),
        },
    )


async def get_job(
    jobs: JobRepository,
    trips: TripRepository,
    events: EventStore,
    queue: JobQueue,
    *,
    user_id: str,
    job_id: str,
    after: int,
    now: datetime,
) -> Job:
    """The job and its events after `after` (the polling fallback, §13.1)."""
    doc = await jobs.get(user_id=user_id, job_id=job_id)
    if doc is None:
        raise not_found("job")
    if await settle_if_lost(jobs, trips, events, queue, doc, now) is None:  # lost: re-read
        doc = await jobs.get(user_id=user_id, job_id=job_id) or doc
    listed = await events.after(
        user_id=user_id, job_id=job_id, after_seq=after, limit=POLL_EVENTS_LIMIT
    )
    return to_job(doc, listed)


def not_cancellable(job_type: str = "resume_review") -> AppError:
    message = (
        "An answer can't be stopped part-way."
        if job_type == "assistant"
        else "Recording a decision can't be cancelled."
    )
    return AppError(409, "job_not_cancellable", message)


async def cancel_job(
    jobs: JobRepository,
    trips: TripRepository,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    job_id: str,
    now: datetime,
    live_demo: bool = False,
) -> Job:
    """Stop planning (PLAN-10, §13.4). A job no worker has started ends `cancelled` at
    once. A running one is flagged: its worker stops at the next node boundary and
    writes `job.cancelled`; a model call under way is left to finish. Once the version
    is saved it is too late, and the plan goes to review as usual.

    A job that has already ended is returned as it is. 404 `job_not_found`, 409
    `job_not_cancellable` for a review decision, 403 `demo_read_only` unless the demo
    may plan (then it may stop what it started)."""
    ensure_can_generate(role, live_demo=live_demo)
    doc = await jobs.get(user_id=user_id, job_id=job_id)
    if doc is None:
        raise not_found("job")
    if doc["status"] in ACTIVE_STATES:
        if doc["type"] not in CANCELLABLE:
            raise not_cancellable(doc["type"])
        ended = await end_job(
            jobs, trips, events, doc, error=CANCELLED, now=now, status="cancelled",
            only_from=("queued",),
        )  # fmt: skip
        if not ended and await jobs.request_cancel(user_id=user_id, job_id=job_id, now=now):
            logger.info("job_cancel_requested", extra={"job_id": job_id, "user_id": user_id})
        elif ended:
            logger.info("job_cancelled", extra={"job_id": job_id, "user_id": user_id})
        doc = await jobs.get(user_id=user_id, job_id=job_id) or doc
    return to_job(doc)


async def llm_calls(
    jobs: JobRepository, log: CallReader, *, user_id: str, job_id: str
) -> JobLlmCalls:
    """The job's model calls and their summary (PLAT-04, T-403). The job is looked up
    by its owner first: the calls carry no user id, only the job's."""
    doc = await jobs.get(user_id=user_id, job_id=job_id)
    if doc is None:
        raise not_found("job")
    calls = await log.list_for_job(str(doc["_id"]))
    return JobLlmCalls(
        job_id=str(doc["_id"]),
        calls=[
            LlmCallRead(
                node=c.node,
                kind=c.kind,
                attempt=c.attempt,
                provider=c.provider,
                model=c.model,
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                latency_ms=round(c.latency_ms, 1),
                outcome=c.outcome,
                at=c.created_at,
            )
            for c in calls
        ],
        summary=summarise(calls),
    )


def sse(event: JobEvent) -> str:
    """One SSE frame. The JSON is a single line, so one `data:` field is enough."""
    return f"id: {event.seq}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"


async def stream_events(
    jobs: JobRepository,
    trips: TripRepository,
    events: EventStore,
    queue: JobQueue,
    *,
    user_id: str,
    job_id: str,
    after: int,
    clock: Clock,
    poll_s: float,
    keepalive_s: float,
    max_s: float,
) -> AsyncGenerator[str, None]:
    """The job's events after `after`, then each new one as it is written (PLAT-02).

    It listens for the doorbell before reading, so an event written in between is
    either in the read or wakes the next one, and it only ever sends seq > the last it
    sent: a reconnect with Last-Event-ID resumes with no gap and no duplicate. It ends
    after a terminal event; after a job that ended without one (a pre-T-120 job, or a
    failed write), once nothing more comes; or after `max_s`, when the client simply
    reconnects. A quiet stream sends a comment every `keepalive_s` so proxies keep it.
    """
    yield f"retry: {RETRY_MS}\n\n"
    last = after
    opened = sent_at = next_lost_check = time.monotonic()
    finishing = False
    with events.listen(job_id) as doorbell:
        while True:
            batch = await events.after(
                user_id=user_id, job_id=job_id, after_seq=last, limit=STREAM_BATCH
            )
            for event in batch:
                yield sse(event)
                last = event.seq
                if event.type in TERMINAL_EVENTS:
                    return
            if batch:
                sent_at = time.monotonic()
                if len(batch) == STREAM_BATCH:
                    continue  # more is waiting: send it now
            elif finishing:
                return  # the job has ended and nothing more came
            else:
                job = await jobs.get(user_id=user_id, job_id=job_id)
                if job is not None and time.monotonic() >= next_lost_check:
                    next_lost_check = time.monotonic() + LOST_CHECK_S
                    job = await settle_if_lost(jobs, trips, events, queue, job, clock())
                if job is None or job["status"] not in ACTIVE_STATES:
                    # Its terminal event is written just after the status: give it a moment.
                    finishing = True
            if time.monotonic() - opened >= max_s:
                return  # the client reconnects with Last-Event-ID and carries on
            rung = await doorbell.wait(poll_s)
            if not rung and time.monotonic() - sent_at >= keepalive_s:
                yield ": keepalive\n\n"
                sent_at = time.monotonic()
