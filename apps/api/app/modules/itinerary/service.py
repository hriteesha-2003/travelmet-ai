"""Reading versions and starting a review (§10.6, §12.2, §13.1, T-130, PLAN-13, ITIN-03).

`POST /versions/{vid}/review`, in order:

1. The version must be yours (404 `version_not_found`) and still under review:
   `proposed` or `needs_review` (409 `version_not_reviewable`). It must be the trip's
   newest version (409 `version_not_current`).
2. `request_changes` is P1 (422 `decision_not_available`). Approving a `needs_review`
   version needs `acknowledge_issues: true` (422 `acknowledgement_required`, ITIN-03).
3. No job may be active for the trip (409 `job_active`, with its id).
4. A `resume_review` job is saved `queued` with the decision, on the generation's
   checkpoint thread; event `job.queued`; the job is queued. A version made by an
   edit or a restore (T-209) has no thread of its own: its job runs on a fresh one,
   and the worker applies the decision directly (as for an expired thread, §10.6).
   If the queue is down, the job fails at once and the user gets 503, as for
   generation. The version and trip change only when the worker applies the decision
   (app/planning/review.py).
"""

from datetime import datetime
from typing import Any

from bson import ObjectId

from app.core.db import Document
from app.core.errors import AppError, DependencyDown, service_unavailable
from app.core.ownership import not_found
from app.core.rate_limit import RateLimiter
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.destinations.repository import DestinationRepository
from app.modules.itinerary.changes import apply_change
from app.modules.itinerary.edits import Edit, ReplaceActivity, edit_content
from app.modules.itinerary.history import summaries
from app.modules.itinerary.repository import REVIEWABLE, VersionRepository
from app.modules.itinerary.schemas import (
    CandidatePool,
    ReviewRequest,
    VersionList,
    VersionRead,
)
from app.modules.jobs.events import EventStore
from app.modules.jobs.queue import JobQueue
from app.modules.jobs.repository import ActiveJobExists, JobRepository
from app.modules.jobs.service import (
    QUEUE_DOWN_ERROR,
    end_job,
    job_active,
    settle_if_lost,
    start_regeneration,
)
from app.modules.jobs.service import resting_status as trip_resting_status
from app.modules.trips.repository import TripRepository

QUEUED = {"approve": "Queued: approving your plan", "reject": "Queued: rejecting your plan"}


async def get_version(versions: VersionRepository, *, user_id: str, version_id: str) -> VersionRead:
    doc = await versions.get(user_id=user_id, version_id=version_id)
    if doc is None:
        raise not_found("version")
    return VersionRead.model_validate({**_without_id(doc), "id": str(doc["_id"])})


async def list_versions(
    versions: VersionRepository, trips: TripRepository, *, user_id: str, trip_id: str
) -> VersionList:
    if await trips.get(user_id=user_id, trip_id=trip_id) is None:
        raise not_found("trip")
    docs = await versions.list_for_trip(user_id=user_id, trip_id=trip_id)
    return VersionList(items=summaries(docs))


async def request_changes(
    versions: VersionRepository,
    trips: TripRepository,
    jobs: JobRepository,
    destinations: DestinationRepository,
    queue: JobQueue,
    limiter: RateLimiter,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    version_id: str,
    body: ReviewRequest,
    now: datetime,
    limit: int,
    window_s: int,
    daily_cap: int | None,
) -> str:
    """PLAN-17 (T-212): "Request changes" plans the chosen days again (every day by
    default) with the traveller's note, which the Planner reads as data. It is a
    regeneration (ADR 0047): pins stay, the other days are kept exactly, and the new
    version goes to review. When it is saved, this version becomes `superseded`, with
    the request recorded as its review.

    The version must be yours, under review and current (404, 409 as for a review).
    422 `note_required` without a note, `invalid_day` for a day not in the trip; the
    generation limits apply (429), and the demo can't (403)."""
    ensure_can_write(role)
    version = await versions.get(user_id=user_id, version_id=version_id)
    if version is None:
        raise not_found("version")
    if version["status"] not in REVIEWABLE:
        raise AppError(
            409,
            "version_not_reviewable",
            "This plan has already been reviewed.",
            details={"status": version["status"]},
        )
    trip = await trips.get(user_id=user_id, trip_id=version["trip_id"])
    if trip is None:
        raise not_found("version")
    if trip.get("current_version_id") != version_id:
        raise AppError(409, "version_not_current", "A newer plan exists for this trip.")
    note = (body.note or "").strip()
    if not note:
        raise AppError(422, "note_required", "Say what you'd like changed.")
    return await start_regeneration(
        jobs,
        trips,
        destinations,
        queue,
        limiter,
        events,
        user_id=user_id,
        role=role,
        trip_id=version["trip_id"],
        day=None,
        days=body.days,
        note=note,
        limit=limit,
        window_s=window_s,
        now=now,
        daily_cap=daily_cap,
    )


async def start_review(
    versions: VersionRepository,
    trips: TripRepository,
    jobs: JobRepository,
    queue: JobQueue,
    events: EventStore,
    *,
    user_id: str,
    role: Role,
    version_id: str,
    body: ReviewRequest,
    now: datetime,
) -> str:
    ensure_can_write(role)  # the demo is read-only (§16.2)
    version = await versions.get(user_id=user_id, version_id=version_id)
    if version is None:
        raise not_found("version")
    generation = version.get("generation") or {}
    if version["status"] not in REVIEWABLE:
        raise AppError(
            409,
            "version_not_reviewable",
            "This plan has already been reviewed.",
            details={"status": version["status"]},
        )
    trip = await trips.get(user_id=user_id, trip_id=version["trip_id"])
    if trip is None:
        raise not_found("version")
    if trip.get("current_version_id") != version_id:
        raise AppError(409, "version_not_current", "A newer plan exists for this trip.")
    if body.decision == "request_changes":
        raise AppError(422, "decision_not_available", "Requesting changes isn't available yet.")
    if body.decision == "approve" and version["status"] == "needs_review":
        if not body.acknowledge_issues:
            raise AppError(
                422,
                "acknowledgement_required",
                "Tick \u201cI understand these issues\u201d to approve this plan.",
            )

    trip_id = version["trip_id"]
    active = await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)
    active = await settle_if_lost(jobs, trips, events, queue, active, now)
    if active is not None:
        raise job_active(str(active["_id"]))

    oid = ObjectId()
    job_id = str(oid)
    note = body.note.strip() if body.note and body.note.strip() else None
    doc: dict[str, Any] = {
        "_id": oid,
        "user_id": user_id,
        "trip_id": trip_id,
        "type": "resume_review",
        "status": "queued",
        # The generation's checkpoint thread: its id is the generation job's (§10.6). A
        # derived version has none; an empty thread makes the worker apply it directly.
        "thread_id": generation.get("job_id") or job_id,
        "version_id": version_id,
        "review": {
            "decision": body.decision,
            "note": note,
            "acknowledged_issues": body.acknowledge_issues,
            "decided_at": now,
        },
        "attempts": 0,
        "error": None,
        "result": None,
        "trip_status_before": trip_resting_status(trip),
        "created_at": now,
        "updated_at": now,
    }
    try:
        await jobs.insert(doc)
    except ActiveJobExists:  # another request for this trip won the race
        raced = await jobs.active_for_trip(user_id=user_id, trip_id=trip_id)
        raise job_active(str(raced["_id"]) if raced else "") from None
    await events.append(
        user_id=user_id, job_id=job_id, type="job.queued", message=QUEUED[body.decision], now=now
    )
    try:
        await queue.enqueue_review(job_id=job_id, user_id=user_id)
    except DependencyDown:
        await end_job(jobs, trips, events, doc, error=QUEUE_DOWN_ERROR, now=now)
        raise service_unavailable() from None
    return job_id


def _without_id(doc: Document) -> Document:
    return {k: v for k, v in doc.items() if k != "_id"}


async def edit_activity(
    versions: VersionRepository,
    trips: TripRepository,
    destinations: DestinationRepository,
    *,
    user_id: str,
    role: Role,
    version_id: str,
    activity_id: str,
    edit: Edit,
    now: datetime,
) -> VersionRead:
    """T-202: one activity changed, under the rules of §11.3 (ADR 0043)."""
    ensure_can_write(role)
    doc = await versions.get(user_id=user_id, version_id=version_id)
    trip = await trips.get(user_id=user_id, trip_id=doc["trip_id"]) if doc else None
    if doc is None or trip is None:
        raise not_found("version")
    slug = (trip.get("destination") or {}).get("slug")
    dataset = await destinations.dataset(slug) if slug else None
    pool = None
    if isinstance(edit, ReplaceActivity):
        saved = await versions.candidates(user_id=user_id, trip_id=doc["trip_id"])
        if saved is not None:
            pool = CandidatePool.model_validate({k: v for k, v in saved.items() if k != "_id"})
    return await apply_change(
        versions,
        trips,
        user_id=user_id,
        role=role,
        version_id=version_id,
        change="edit",
        content=edit_content(edit, activity_id, trip, dataset, now, pool),
        now=now,
        revision=edit.revision,
    )
