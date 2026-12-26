"""HTTP routes for share links and exports (§12.2, ITIN-07, ITIN-08), under /api/v1."""

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from app.core.clock import ClockDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.itinerary.repository import VersionRepoDep
from app.modules.sharing import service
from app.modules.sharing.repository import ShareRepoDep
from app.modules.sharing.schemas import SharedPlan, ShareLink
from app.modules.trips.repository import TripRepoDep

router = APIRouter(tags=["sharing"])


@router.post("/trips/{trip_id}/share")
async def share_trip(
    trip_id: str, user: CurrentUserDep, trips: TripRepoDep, shares: ShareRepoDep, clock: ClockDep
) -> ShareLink:
    """A read-only link to the trip's approved plan (ITIN-07): made on the first ask,
    the same link after that. 409 `nothing_to_share` before a plan is approved; 404
    `trip_not_found`; 403 `demo_read_only` for the demo account."""
    return await service.share(
        trips, shares, user_id=user.id, role=user.role, trip_id=trip_id, now=clock()
    )


@router.get("/trips/{trip_id}/share")
async def get_share(
    trip_id: str, user: CurrentUserDep, trips: TripRepoDep, shares: ShareRepoDep
) -> ShareLink:
    """The trip's link, or nulls while it isn't shared."""
    return await service.link(trips, shares, user_id=user.id, trip_id=trip_id)


@router.delete("/trips/{trip_id}/share", status_code=status.HTTP_204_NO_CONTENT)
async def stop_sharing(
    trip_id: str, user: CurrentUserDep, trips: TripRepoDep, shares: ShareRepoDep
) -> Response:
    """Stop sharing (ITIN-07): the link stops working at once. 403 `demo_read_only`."""
    await service.stop_sharing(trips, shares, user_id=user.id, role=user.role, trip_id=trip_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/shared/{token}")
async def shared_trip(
    token: Annotated[str, Path(max_length=64)],
    shares: ShareRepoDep,
    trips: TripRepoDep,
    versions: VersionRepoDep,
    clock: ClockDep,
) -> SharedPlan:
    """A shared trip, for anyone with its link: no sign-in (S13). Only the approved plan
    and what it costs; nothing about the traveller. 404 `share_not_found` for any link
    that doesn't lead to one."""
    return await service.shared_plan(shares, trips, versions, token=token, now=clock())


@router.get(
    "/versions/{version_id}/export.ics",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}, "description": "An iCalendar file"}},
)
async def export_ics(
    version_id: str,
    user: CurrentUserDep,
    trips: TripRepoDep,
    versions: VersionRepoDep,
    clock: ClockDep,
) -> Response:
    """The plan as a calendar file (ITIN-08): one event per stop, in UTC. 404
    `version_not_found`."""
    name, body = await service.export_ics(
        trips, versions, user_id=user.id, version_id=version_id, now=clock()
    )
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
