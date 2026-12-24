"""HTTP routes for itinerary versions (§12.2, T-130), mounted under /api/v1.

Thin: parse, call, respond. Every lookup is by id *and* user id: someone else's
version or trip is a 404 (AUTH-04).
"""

from typing import Annotated

from fastapi import APIRouter, Body, Query, status

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.itinerary import alternatives, history, service
from app.modules.itinerary.alternatives import CandidateList
from app.modules.itinerary.edits import ActivityEdit
from app.modules.itinerary.repository import VersionRepoDep
from app.modules.itinerary.schemas import ReviewRequest, VersionList, VersionRead
from app.modules.jobs.events import EventStoreDep
from app.modules.jobs.queue import JobQueueDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.jobs.schemas import JobAccepted
from app.modules.trips.repository import TripRepoDep

router = APIRouter(tags=["versions"])


@router.get("/trips/{trip_id}/versions")
async def list_versions(
    trip_id: str, user: CurrentUserDep, versions: VersionRepoDep, trips: TripRepoDep
) -> VersionList:
    """The trip's itinerary versions, newest first. 404 `trip_not_found`."""
    return await service.list_versions(versions, trips, user_id=user.id, trip_id=trip_id)


@router.get("/trips/{trip_id}/candidates")
async def list_candidates(
    trip_id: str,
    near: Annotated[str, Query(min_length=1, max_length=40)],
    user: CurrentUserDep,
    versions: VersionRepoDep,
    trips: TripRepoDep,
) -> CandidateList:
    """Up to 3 places near stop `near` of the trip's current version, of the same kind
    and not already in the plan (ITIN-05). They are the planner's own candidates. An
    empty list says why in `reason`. 404 `trip_not_found`, `version_not_found` or
    `activity_not_found`."""
    return await alternatives.list_nearby(
        versions, trips, user_id=user.id, trip_id=trip_id, activity_id=near
    )


@router.get("/versions/{version_id}")
async def get_version(
    version_id: str, user: CurrentUserDep, versions: VersionRepoDep
) -> VersionRead:
    """One itinerary version: days, budget, issues, review (§11.4). 404 `version_not_found`."""
    return await service.get_version(versions, user_id=user.id, version_id=version_id)


@router.post("/versions/{version_id}/review", status_code=status.HTTP_202_ACCEPTED)
async def review_version(
    version_id: str,
    body: ReviewRequest,
    user: CurrentUserDep,
    versions: VersionRepoDep,
    trips: TripRepoDep,
    jobs: JobRepoDep,
    queue: JobQueueDep,
    events: EventStoreDep,
    destinations: DestinationRepoDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> JobAccepted:
    """Approve or reject the plan (PLAN-13, ITIN-03), or request changes (PLAN-17).
    Returns at once with a job: follow it on `GET /jobs/{job_id}/events`.

    Approve and reject queue a `resume_review` job. `request_changes` needs a `note`
    and may name `days` (default: every day); it queues a regeneration that plans
    those days again with the note, and the result is a new version to review.

    404 `version_not_found`; 409 `version_not_reviewable`, `version_not_current`,
    `job_active` (details.job_id); 422 `acknowledgement_required` (approving a
    `needs_review` plan without `acknowledge_issues`), `note_required`, `invalid_day`;
    429 `rate_limited` for request_changes; 503 `service_unavailable` if the job queue
    is down.
    """
    if body.decision == "request_changes":
        job_id = await service.request_changes(
            versions,
            trips,
            jobs,
            destinations,
            queue,
            limiter,
            events,
            user_id=user.id,
            role=user.role,
            version_id=version_id,
            body=body,
            now=clock(),
            limit=settings.generation_limit,
            window_s=settings.generation_window_s,
            daily_cap=settings.llm_daily_generation_cap,
        )
        return JobAccepted(job_id=job_id)
    job_id = await service.start_review(
        versions,
        trips,
        jobs,
        queue,
        events,
        user_id=user.id,
        role=user.role,
        version_id=version_id,
        body=body,
        now=clock(),
    )
    return JobAccepted(job_id=job_id)


@router.patch("/versions/{version_id}/activities/{activity_id}")
async def edit_activity(
    version_id: str,
    activity_id: str,
    edit: Annotated[ActivityEdit, Body()],
    user: CurrentUserDep,
    versions: VersionRepoDep,
    trips: TripRepoDep,
    destinations: DestinationRepoDep,
    clock: ClockDep,
) -> VersionRead:
    """Change one stop: its time, note or pin, remove it, move it (T-203) or replace it
    with one of its 3 nearby candidates (T-204, 422 `not_a_candidate`) (ITIN-04, ITIN-05).

    The budget and the legs are worked out again with no LLM call (BUD-04). A version
    under review changes in place; an approved one becomes a new version (§11.3). Send
    the version's `revision`: 409 `version_changed` if it moved on. 409
    `version_not_current` for an older version. 404 for someone else's version, or
    `activity_not_found`. 403 `demo_read_only` for the demo account.
    """
    return await service.edit_activity(
        versions,
        trips,
        destinations,
        user_id=user.id,
        role=user.role,
        version_id=version_id,
        activity_id=activity_id,
        edit=edit,
        now=clock(),
    )


@router.post("/versions/{version_id}/restore", status_code=status.HTTP_201_CREATED)
async def restore_version(
    version_id: str,
    user: CurrentUserDep,
    versions: VersionRepoDep,
    trips: TripRepoDep,
    clock: ClockDep,
) -> VersionRead:
    """Bring back an earlier version exactly as it was, as a new version for review
    (ITIN-06, §11.3, T-209). Nothing is planned or priced again. 409
    `version_is_current` for the current version, 409 `job_running` while the trip is
    being planned, 404 for someone else's version, 403 `demo_read_only`."""
    return await history.restore_version(
        versions, trips, user_id=user.id, role=user.role, version_id=version_id, now=clock()
    )
