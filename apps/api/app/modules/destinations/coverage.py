"""Coverage tiers and what each allows (TRIP-08, §8.7, T-134).

- Curated: inside a curated destination's radius (its dataset passed the audit).
- Map-only: at least MIN_ATTRACTIONS attractions and MIN_FOOD food places in OSM
  within the search radius, no curated dataset. Planned without prices.
- Insufficient: below those minimums. The trip can be saved; generation is refused
  with an explanation and the supported destinations.
- Unchecked: the counts could not be read yet (Overpass busy, nothing cached). Not
  a guess: generation re-checks the counts in its research step (§9.2) and fails
  `places_unavailable` if they are still missing or too low.
"""

from dataclasses import dataclass

from app.core.errors import AppError
from app.core.provenance import SourceRef
from app.integrations.base import Unavailable
from app.integrations.places import (
    OSM_ATTRIBUTION,
    OSM_LICENCE,
    OSM_NAME,
    OverpassPlaces,
    PlacesResult,
)
from app.modules.destinations.repository import CuratedArea, DestinationRepository
from app.modules.destinations.schemas import (
    Coverage,
    CoverageTier,
    PlaceCounts,
    SupportedDestination,
)
from app.modules.destinations.service import coverage_at

# §8.7 starting thresholds (A-16: tuned after the audit).
MIN_ATTRACTIONS = 15
MIN_FOOD = 15


@dataclass(frozen=True)
class TierRules:
    can_generate: bool
    costs_available: bool  # curated prices exist (otherwise budget "cannot estimate")


RULES: dict[CoverageTier, TierRules] = {
    "curated": TierRules(can_generate=True, costs_available=True),
    "map_only": TierRules(can_generate=True, costs_available=False),
    "insufficient": TierRules(can_generate=False, costs_available=False),
    "unchecked": TierRules(can_generate=True, costs_available=False),
}


def tier_from_counts(attractions: int, food: int) -> CoverageTier:
    return "map_only" if attractions >= MIN_ATTRACTIONS and food >= MIN_FOOD else "insufficient"


def from_places(result: PlacesResult) -> Coverage:
    attractions, food = result.counts["attraction"], result.counts["food"]
    return Coverage(
        tier=tier_from_counts(attractions, food),
        counts=PlaceCounts(
            attractions=attractions,
            food=food,
            radius_m=result.radius_m,
            retrieved_at=result.retrieved_at,
            source=_osm_counts_source(result),
        ),
    )


def _osm_counts_source(result: PlacesResult) -> SourceRef:
    return SourceRef(
        type="osm",
        name=OSM_NAME,
        retrieved_at=result.retrieved_at,
        status="verified",
        confidence="high",
        licence=OSM_LICENCE,
        attribution=OSM_ATTRIBUTION,
    )


async def assess(
    lat: float,
    lon: float,
    country_code: str | None,
    areas: list[CuratedArea],
    places: OverpassPlaces,
    *,
    fetch: bool,
) -> Coverage:
    """The tier for a point. `fetch=False` reads only the cache (used when saving a
    trip, so a slow Overpass never holds up the save); `fetch=True` may query it."""
    curated = coverage_at(lat, lon, country_code, areas)
    if curated.tier == "curated":
        return curated
    result: PlacesResult | Unavailable | None = (
        await places.around(lat, lon) if fetch else await places.cached(lat, lon)
    )
    if result is None or isinstance(result, Unavailable):
        return Coverage(tier="unchecked")
    return from_places(result)


async def supported(repo: DestinationRepository) -> list[SupportedDestination]:
    return [
        SupportedDestination(slug=slug, name=name, country=country)
        for slug, name, country in await repo.curated_names()
    ]


def ensure_can_generate(tier: CoverageTier, supported: list[SupportedDestination]) -> None:
    """Refuse to plan an Insufficient destination (§8.7, error coverage_insufficient)."""
    if RULES[tier].can_generate:
        return
    names = ", ".join(d.name for d in supported)
    hint = f" Fully supported destinations: {names}." if names else ""
    raise AppError(
        409,
        "coverage_insufficient",
        "There isn't enough map data around this destination to plan a trip yet." + hint,
        details={"supported": [d.model_dump() for d in supported]},
    )
