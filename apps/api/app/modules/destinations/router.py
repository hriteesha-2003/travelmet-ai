"""HTTP routes for destinations (§12.2), mounted under /api/v1. Thin: parse, call, respond."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.integrations.geocoding import MAX_QUERY_LENGTH, MAX_RESULTS, GeocoderDep
from app.integrations.places import PlacesDep
from app.integrations.weather import WeatherDep
from app.integrations.wiki import WikiDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations import coverage, featured, service
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.destinations.schemas import (
    CheapestPlan,
    Coverage,
    DestinationSearchResponse,
    FeaturedDestination,
    SupportedDestination,
)
from app.modules.trips.options import MAX_DAYS, MAX_TRAVELLERS, MIN_DAYS, MIN_TRAVELLERS, StayTier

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


@router.get("/featured")
async def featured_destinations(
    repo: DestinationRepoDep,
    wiki: WikiDep,
    weather: WeatherDep,
    clock: ClockDep,
    response: Response,
) -> list[FeaturedDestination]:
    """The landing page's cities, live (DISC-02, ADR 0073). No sign-in: nothing here is
    about a user. Each curated destination comes with its Wikipedia summary and Commons
    photo (with author and licence) and today's forecast; a part that couldn't be
    fetched is null. Browsers and proxies may keep the answer for 10 minutes.
    """
    response.headers["Cache-Control"] = "public, max-age=600"
    return await featured.featured(repo, wiki, weather, now=clock())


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
    settings: SettingsDep,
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
    found = await coverage.assess(lat, lon, code, areas, places, fetch=True)
    web = settings.tavily_api_key is not None and found.tier in ("map_only", "unchecked")
    return found.model_copy(update={"web_prices": web})


@router.get("/cheapest-plan")
async def cheapest_plan(
    _user: CurrentUserDep,
    repo: DestinationRepoDep,
    clock: ClockDep,
    slug: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")],
    days: Annotated[int, Query(ge=MIN_DAYS, le=MAX_DAYS)],
    travellers: Annotated[int, Query(ge=MIN_TRAVELLERS, le=MAX_TRAVELLERS)],
    stay_tier: StayTier,
) -> CheapestPlan:
    """The cheapest plan a curated destination allows (§19.1, PREF-03, T-106).

    The trip form multiplies it by the user's saved budget band to suggest a budget.
    404 `destination_not_found` for a slug with no curated dataset.
    """
    return await service.cheapest_plan(
        repo, slug=slug, days=days, travellers=travellers, tier=stay_tier, now=clock()
    )
