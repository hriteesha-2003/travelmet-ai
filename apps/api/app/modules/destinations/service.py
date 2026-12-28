"""Destination search: Photon results plus each one's coverage tier (TRIP-03, TRIP-08).

Search is limited per user (§16.3, T-404): past the limit it answers 429 `rate_limited`
with `Retry-After`, and Photon is not asked. If the limit store is down the search goes
on unlimited, with a warning: Photon is still held to one request a second per process,
and a Redis outage shouldn't stop anyone filling in a trip (ADR 0029).
"""

import logging
import math
from datetime import datetime

from app.core.errors import AppError, DependencyDown
from app.core.provenance import Fact, SourceRef, unavailable
from app.core.rate_limit import RateLimiter, rate_limited
from app.integrations.base import Unavailable
from app.integrations.geocoding import PhotonGeocoder, Place, TimeZone
from app.modules.destinations.dataset import curated_source
from app.modules.destinations.repository import CuratedArea, DestinationRepository
from app.modules.destinations.schemas import (
    BandAmounts,
    CheapestPlan,
    Coverage,
    DestinationSearchResponse,
    DestinationSuggestion,
)
from app.modules.trips.options import StayTier
from app.planning.minimum_cost import BAND_MULTIPLE, band_amount, minimum_cost

EARTH_RADIUS_KM = 6371.0088


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def coverage_at(
    lat: float, lon: float, country_code: str | None, areas: list[CuratedArea]
) -> Coverage:
    """Curated when the point lies inside a curated destination's search radius.

    Everything else is "unchecked" until T-134 counts OSM places for the
    Map-only / Insufficient split. A tier is never guessed. Used by search
    (T-108) and again at trip creation (T-109), so a client can't claim a tier.
    """
    best: tuple[float, CuratedArea] | None = None
    for area in areas:
        if area.country_code and country_code and area.country_code != country_code:
            continue
        d = distance_km(lat, lon, area.lat, area.lon)
        if d <= area.radius_km and (best is None or d < best[0]):
            best = (d, area)
    if best is None:
        return Coverage(tier="unchecked")
    return Coverage(tier="curated", curated_slug=best[1].slug)


def coverage_for(place: Place, areas: list[CuratedArea]) -> Coverage:
    return coverage_at(place.lat, place.lon, place.country_code, areas)


def merge_lookalikes(places: list[Place]) -> list[Place]:
    """Keep one result per name, region and country, in Photon's ranking order.

    Photon often returns a city and its surrounding district or county under the
    same name ("Jaipur, Rajasthan, India" twice). The user can't tell them apart,
    and the first is Photon's best match, so the rest are dropped.
    """
    seen: set[tuple[str, str, str]] = set()
    kept: list[Place] = []
    for place in places:
        key = (place.name.casefold(), (place.region or "").casefold(), place.country_code or "")
        if key not in seen:
            seen.add(key)
            kept.append(place)
    return kept


logger = logging.getLogger(__name__)


async def within_search_limit(
    limiter: RateLimiter, *, user_id: str, limit: int, window_s: int, now: datetime
) -> None:
    """Count one search; raise 429 past `limit` in any `window_s` seconds."""
    try:
        decision = await limiter.hit(
            f"autocomplete:{user_id}", limit=limit, window_s=window_s, now=now
        )
    except DependencyDown:
        logger.warning("autocomplete_limit_unchecked")
        return
    if not decision.allowed:
        wait = decision.retry_after_s
        raise rate_limited(
            wait,
            f"Too many searches. You can search again in {wait} second{'s' if wait != 1 else ''}.",
        )


async def search(
    geocoder: PhotonGeocoder,
    repo: DestinationRepository,
    limiter: RateLimiter,
    query: str,
    limit: int,
    *,
    user_id: str,
    rate_limit: int,
    rate_window_s: int,
    now: datetime,
) -> DestinationSearchResponse:
    await within_search_limit(
        limiter, user_id=user_id, limit=rate_limit, window_s=rate_window_s, now=now
    )
    result = await geocoder.search(query, limit=limit)
    if isinstance(result, Unavailable):
        # Photon refuses some hosts' shared addresses (seen on Render's free plan): the
        # curated destinations are still found by name, from our own datasets.
        found = await curated_by_name(repo, query, limit, now=now)
        if found:
            return found
        names = ", ".join(a.name for a in await repo.featured())
        hint = f" Meanwhile you can still pick one of: {names}." if names else ""
        raise AppError(
            503,
            "geocoding_unavailable",
            f"Search is temporarily unavailable. Please try again in a moment.{hint}",
        )
    places = merge_lookalikes(result)
    areas = await repo.curated_areas() if places else []
    return DestinationSearchResponse(
        items=[
            DestinationSuggestion(**place.model_dump(), coverage=coverage_for(place, areas))
            for place in places
        ]
    )


CURATED_LIST = "Travelmet's curated destinations"


async def curated_by_name(
    repo: DestinationRepository, query: str, limit: int, *, now: datetime
) -> DestinationSearchResponse | None:
    """The curated destinations whose name holds the query, as suggestions, when
    the geocoder can't answer. Their centre and time zone come from the dataset."""
    wanted = query.strip().casefold()
    if len(wanted) < 2:
        return None
    found = [a for a in await repo.featured() if wanted in a.name.casefold()]
    # Names that start with the query first ("ko" → Kolkata), then the rest ("ka" → Kolkata).
    areas = sorted(found, key=lambda a: not a.name.casefold().startswith(wanted))[:limit]
    if not areas:
        return None
    source = SourceRef(type="curated", name=CURATED_LIST, retrieved_at=now, status="verified",
                       confidence="high")  # fmt: skip
    curated = await repo.curated_areas()
    items = []
    for area in areas:
        place = Place(
            name=area.name, region=None, country=area.country, country_code=area.country_code,
            lat=area.lat, lon=area.lon, kind="city", osm_id=None,
            time_zone=TimeZone(value=area.time_zone, source=source), source=source,
        )  # fmt: skip
        items.append(
            DestinationSuggestion(**place.model_dump(), coverage=coverage_for(place, curated))
        )
    return DestinationSearchResponse(items=items)


CHEAPEST = "Cheapest plan at this stay tier"
BAND = "Budget band × cheapest plan"


async def cheapest_plan(
    repo: DestinationRepository,
    *,
    slug: str,
    days: int,
    travellers: int,
    tier: StayTier,
    now: datetime,
) -> CheapestPlan:
    """PREF-03, T-106: what a budget band is a multiple of (app/planning/minimum_cost.py).
    404 `destination_not_found` when the slug has no curated dataset."""
    dataset = await repo.dataset(slug)
    if dataset is None:
        raise AppError(404, "destination_not_found", "There is no curated data for this place.")
    minimum = minimum_cost(dataset, days=days, travellers=travellers, tier=tier)
    prices = curated_source(
        type="cost_index",
        name=f"{dataset.name} cost index",
        reviewed_at=dataset.reviewed_at,
        now=now,
    )
    if minimum is None:
        missing: Fact[int] = Fact(value=None, source=unavailable(CHEAPEST, "no_stay_or_meal_price"))
        amount, by_band = missing, BandAmounts(tight=missing, moderate=missing, generous=missing)
    else:
        cheapest = SourceRef(type="derived", name=CHEAPEST, status="estimated", inputs=[prices])
        amount = Fact(value=minimum, source=cheapest)
        band = SourceRef(type="derived", name=BAND, status="estimated", inputs=[cheapest])
        by_band = BandAmounts(
            **{
                b: Fact(value=band_amount(minimum, b, dataset.currency), source=band)
                for b in BAND_MULTIPLE
            }
        )
    return CheapestPlan(
        slug=slug,
        days=days,
        travellers=travellers,
        stay_tier=tier,
        currency=dataset.currency,  # type: ignore[arg-type]  # checked when the dataset loads
        amount_minor=amount,
        by_band=by_band,
    )
