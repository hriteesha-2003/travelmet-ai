"""HTTP routes for itinerary versions (§12.2, T-130), mounted under /api/v1.

Thin: parse, call, respond. Every lookup is by id *and* user id: someone else's
version or trip is a 404 (AUTH-04).
"""

from fastapi import APIRouter, status

from app.core.clock import ClockDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.itinerary import service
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
    clock: ClockDep,
) -> JobAccepted:
    """Approve or reject the plan (PLAN-13, ITIN-03). Returns at once with a
    `resume_review` job: follow it on `GET /jobs/{job_id}/events` for the outcome.

    404 `version_not_found`; 409 `version_not_reviewable`, `version_not_current`,
    `job_active` (details.job_id); 422 `acknowledgement_required` (approving a
    `needs_review` plan without `acknowledge_issues`), `decision_not_available`
    (`request_changes`, P1); 503 `service_unavailable` if the job queue is down.
    """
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
