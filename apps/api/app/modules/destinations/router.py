"""HTTP routes for destinations (§12.2), mounted under /api/v1. Thin: parse, call, respond."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.integrations.geocoding import MAX_QUERY_LENGTH, MAX_RESULTS, GeocoderDep
from app.integrations.places import PlacesDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations import coverage, service
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.destinations.schemas import (
    Coverage,
    DestinationSearchResponse,
    SupportedDestination,
)

router = APIRouter(prefix="/destinations", tags=["destinations"])


@router.get("/search")
async def search_destinations(
    user: CurrentUserDep,
    geocoder: GeocoderDep,
    repo: DestinationRepoDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    clock: ClockDep,
    q: Annotated[str, Query(max_length=MAX_QUERY_LENGTH, description="What the user typed")],
    limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 5,
) -> DestinationSearchResponse:
    """Autocomplete with coverage tier (DATA-01, TRIP-03, TRIP-08).

    Queries under 2 characters return no items without calling the geocoder.
    429 `rate_limited` with `Retry-After` past AUTOCOMPLETE_LIMIT searches a window per
    user (default 60 a minute, §16.3).
    503 `geocoding_unavailable` when Photon fails and nothing is cached.
    """
    return await service.search(
        geocoder,
        repo,
        limiter,
        q,
        limit,
        user_id=user.id,
        rate_limit=settings.autocomplete_limit,
        rate_window_s=settings.autocomplete_window_s,
        now=clock(),
    )


@router.get("/supported")
async def supported_destinations(
    _user: CurrentUserDep, repo: DestinationRepoDep
) -> list[SupportedDestination]:
    """The curated destinations, where every feature works, prices included (§8.6).

    An Insufficient trip names them, since it can't be planned (§8.7, T-133).
    """
    return await coverage.supported(repo)


@router.get("/coverage")
async def destination_coverage(
    _user: CurrentUserDep,
    places: PlacesDep,
    repo: DestinationRepoDep,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    country_code: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
) -> Coverage:
    """The coverage tier of a chosen place, with the OSM counts behind it (TRIP-08, §8.7).

    Called once when the user picks a destination. It may query Overpass (cached 7
    days, and reused when the plan is generated). If Overpass can't answer, the tier
    is `unchecked`; the trip can still be saved and generation checks again.
    """
    areas = await repo.curated_areas()
    code = country_code.upper() if country_code else None
    return await coverage.assess(lat, lon, code, areas, places, fetch=True)
