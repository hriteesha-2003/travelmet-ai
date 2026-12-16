"""Destination search: Photon results plus each one's coverage tier (TRIP-03, TRIP-08)."""

import math

from app.core.errors import AppError
from app.integrations.base import Unavailable
from app.integrations.geocoding import PhotonGeocoder, Place
from app.modules.destinations.repository import CuratedArea, DestinationRepository
from app.modules.destinations.schemas import (
    Coverage,
    DestinationSearchResponse,
    DestinationSuggestion,
)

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


async def search(
    geocoder: PhotonGeocoder, repo: DestinationRepository, query: str, limit: int
) -> DestinationSearchResponse:
    result = await geocoder.search(query, limit=limit)
    if isinstance(result, Unavailable):
        raise AppError(
            503,
            "geocoding_unavailable",
            "Search is temporarily unavailable. Please try again in a moment.",
        )
    places = merge_lookalikes(result)
    areas = await repo.curated_areas() if places else []
    return DestinationSearchResponse(
        items=[
            DestinationSuggestion(**place.model_dump(), coverage=coverage_for(place, areas))
            for place in places
        ]
    )
