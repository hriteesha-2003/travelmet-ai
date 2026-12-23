"""HTTP routes for trips (§12.2), mounted under /api/v1. Thin: parse, call, respond.

Every route needs a signed-in user, and every lookup is by trip id *and* user id:
another user's trip is a 404, never a 403 (AUTH-04).
"""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.clock import ClockDep
from app.integrations.places import PlacesDep
from app.integrations.timezones import TimeZonesDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.trips import service
from app.modules.trips.repository import Group, TripRepoDep
from app.modules.trips.schemas import Trip, TripCreate, TripPage

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_trip(
    body: TripCreate,
    user: CurrentUserDep,
    repo: TripRepoDep,
    destinations: DestinationRepoDep,
    time_zones: TimeZonesDep,
    places: PlacesDep,
    clock: ClockDep,
) -> Trip:
    """Create a draft trip (TRIP-01, TRIP-02, TRIP-03).

    The server works out the destination's time zone and coverage tier itself.
    422 `validation_error` lists each invalid field in `details.fields`.
    """
    return await service.create(
        repo,
        destinations,
        time_zones,
        places,
        user_id=user.id,
        role=user.role,
        body=body,
        now=clock(),
    )


@router.get("")
async def list_trips(
    user: CurrentUserDep,
    repo: TripRepoDep,
    jobs: JobRepoDep,
    clock: ClockDep,
    group: Group = "upcoming",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> TripPage:
    """The user's trips in one group (TRIP-04): `upcoming`, `in_review` or `past`.

    Cursor-paginated: pass `next_cursor` back as `cursor` for the next page. A trip
    being planned carries `active_job_id`, so the UI can follow its progress.
    """
    return await service.list_trips(
        repo, jobs, user_id=user.id, group=group, cursor=cursor, limit=limit, now=clock()
    )


@router.get("/{trip_id}")
async def get_trip(
    trip_id: str, user: CurrentUserDep, repo: TripRepoDep, jobs: JobRepoDep, clock: ClockDep
) -> Trip:
    """One trip. 404 `trip_not_found` if it doesn't exist or isn't yours."""
    return await service.get(repo, jobs, user_id=user.id, trip_id=trip_id, now=clock())
