"""HTTP routes for trips (§12.2), mounted under /api/v1. Thin: parse, call, respond.

Every route needs a signed-in user, and every lookup is by trip id *and* user id:
another user's trip is a 404, never a 403 (AUTH-04).
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.integrations.places import PlacesDep
from app.integrations.timezones import TimeZonesDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.trips import service
from app.modules.trips.deletion import TripDeletionDep
from app.modules.trips.options import MAX_TRAVELLERS, MIN_DAYS, MIN_TRAVELLERS
from app.modules.trips.repository import Group, TripRepoDep
from app.modules.trips.schemas import Trip, TripCreate, TripLimits, TripPage, TripUpdate

router = APIRouter(prefix="/trips", tags=["trips"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_trip(
    body: TripCreate,
    user: CurrentUserDep,
    repo: TripRepoDep,
    destinations: DestinationRepoDep,
    time_zones: TimeZonesDep,
    places: PlacesDep,
    settings: SettingsDep,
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
        max_days=settings.max_trip_days,
    )


@router.get("/limits")
async def trip_limits(settings: SettingsDep) -> TripLimits:
    """The trip rules this server applies (D-24, TRIP-10): 1–7 days, or 1–14 when long
    trips are on. Public, so the landing search checks the same rule."""
    return TripLimits(
        min_days=MIN_DAYS,
        max_days=settings.max_trip_days,
        min_travellers=MIN_TRAVELLERS,
        max_travellers=MAX_TRAVELLERS,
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


@router.patch("/{trip_id}")
async def update_trip(
    trip_id: str,
    body: TripUpdate,
    user: CurrentUserDep,
    repo: TripRepoDep,
    jobs: JobRepoDep,
    destinations: DestinationRepoDep,
    time_zones: TimeZonesDep,
    places: PlacesDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Trip:
    """Change the trip's details (TRIP-05). Send only what changes. Changing the
    destination, dates, travellers or budget of a planned trip sets `out_of_date`.
    404 `trip_not_found`, 409 `job_running`, 422 `validation_error`, 403
    `demo_read_only`."""
    return await service.update(
        repo,
        jobs,
        destinations,
        time_zones,
        places,
        user_id=user.id,
        role=user.role,
        trip_id=trip_id,
        body=body,
        now=clock(),
        max_days=settings.max_trip_days,
    )


@router.delete("/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trip(
    trip_id: str, user: CurrentUserDep, repo: TripRepoDep, deletion: TripDeletionDep
) -> Response:
    """Delete the trip with its versions, jobs, events and model calls (TRIP-06).
    404 `trip_not_found`, 409 `job_running` while a plan is being made, 403
    `demo_read_only`."""
    await service.delete(repo, deletion, user_id=user.id, role=user.role, trip_id=trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
