"""Research places (§10.2): OpenStreetMap places around the destination → `candidates`.

Every place gets a typical visit time from the curated durations and a score from
interest match and distance from the centre (app/planning/rules.py). The best of
each category are kept, best first, as many per trip day as clustering may need.

The places adapter retries twice itself (ADAPTER_RETRIES). If the places are still
unavailable, or fewer than the Map-only minimums, the job fails `places_unavailable`:
the itinerary cannot be built from data that isn't there.
"""

import logging
from datetime import datetime

from langgraph.runtime import Runtime

from app.core.provenance import Fact, SourceRef
from app.integrations.base import Unavailable
from app.integrations.places import Place
from app.modules.destinations.coverage import MIN_ATTRACTIONS, MIN_FOOD
from app.modules.destinations.dataset import Durations, curated_source
from app.modules.destinations.service import distance_km
from app.planning.deps import PlanDeps, step
from app.planning.rules import (
    ATTRACTIONS_PER_DAY,
    FOOD_PER_DAY,
    INTEREST_WEIGHT,
    NEAR_WEIGHT,
    SIGNAL_WEIGHT,
    interests_of,
)
from app.planning.state import Candidate, Candidates, PlanContext, PlanState
from app.planning.workflow import PlanningFailed

logger = logging.getLogger(__name__)

NODE = "research_places"
UNAVAILABLE = "Place data is unavailable right now. Try again in a few minutes."  # §17
TOO_FEW = "There isn't enough map data around this destination to plan a trip yet."
DURATIONS_NAME = "Typical visit time"

# The OSM tags later steps read: hours and fees (critic, costs), cuisine and diet (meal
# candidates), indoor (weather hints), wikidata and images (place details). The rest
# stay in the cached Overpass result.
KEEP_TAGS = frozenset(
    {
        "opening_hours",
        "fee",
        "charge",
        "cuisine",
        "indoor",
        "wheelchair",
        "website",
        "wikidata",
        "wikipedia",
        "wikimedia_commons",
        "image",
        "museum",
        "historic",
        "tourism",
        "amenity",
        "leisure",
        "shop",
    }
)


async def research_places(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    context = state["context"]
    async with step(deps, NODE, "Finding places that match your interests"):  # §S6
        candidates = await find_candidates(deps, context)
    kept = len(candidates.attractions) + len(candidates.food)
    await deps.job.progress.node(
        "completed",
        NODE,
        f"Found {kept} candidate places",  # the planning screen's wording (§S6)
        {
            "places": kept,
            "attractions": candidates.found_attractions,
            "food": candidates.found_food,
            "kept_attractions": len(candidates.attractions),
            "kept_food": len(candidates.food),
            "radius_m": candidates.radius_m,
        },
    )
    return {"candidates": candidates}


async def find_candidates(deps: PlanDeps, context: PlanContext) -> Candidates:
    services = deps.services
    area = context.search
    result = await services.places.around(area.lat, area.lon, radius_m=area.radius_m)
    if isinstance(result, Unavailable):
        raise PlanningFailed("places_unavailable", UNAVAILABLE)
    found_attractions, found_food = result.counts["attraction"], result.counts["food"]
    if found_attractions < MIN_ATTRACTIONS or found_food < MIN_FOOD:
        logger.info(
            "places_too_few",
            extra={"job_id": deps.job.job_id, "attractions": found_attractions, "food": found_food},
        )
        raise PlanningFailed("places_unavailable", TOO_FEW)

    durations, duration_source = await _durations(deps, context, services.clock())
    days = len(context.dates)

    def ranked(category: str, keep: int) -> list[Candidate]:
        pool = [
            _candidate(p, context, result.radius_m, durations, duration_source)
            for p in result.places
            if p.category == category
        ]
        pool.sort(key=lambda c: (-c.score, c.distance_m, c.id))
        return pool[:keep]

    return Candidates(
        attractions=ranked("attraction", ATTRACTIONS_PER_DAY * days),
        food=ranked("food", FOOD_PER_DAY * days),
        found_attractions=found_attractions,
        found_food=found_food,
        radius_m=result.radius_m,
        retrieved_at=result.retrieved_at,
    )


async def _durations(
    deps: PlanDeps, context: PlanContext, now: datetime
) -> tuple[Durations, SourceRef]:
    """The destination's own visit times when its dataset has them, else the shared
    defaults. Both are Travelmet estimates, labelled "Typical" (§8.2)."""
    datasets = deps.services.destinations
    dataset = await datasets.dataset(context.dataset_slug) if context.dataset_slug else None
    if dataset is not None and dataset.durations is not None:
        source = curated_source(
            type="curated", name=DURATIONS_NAME, reviewed_at=dataset.reviewed_at, now=now
        )
        return dataset.durations, source
    defaults = await datasets.defaults()
    if defaults is None:
        # Seeded with the datasets (scripts/seed_destinations.py): an operator error.
        logger.error("durations_missing", extra={"job_id": deps.job.job_id})
        raise RuntimeError("visit durations are not seeded")
    reviewed = max(r.accessed for r in defaults.refs if r.id in defaults.durations.refs)
    source = curated_source(type="curated", name=DURATIONS_NAME, reviewed_at=reviewed, now=now)
    return defaults.durations, source


def _candidate(
    place: Place,
    context: PlanContext,
    radius_m: int,
    durations: Durations,
    duration_source: SourceRef,
) -> Candidate:
    area = context.search
    distance = distance_km(area.lat, area.lon, place.lat, place.lon) * 1000
    interests = interests_of(place.kind, place.tags)
    wanted = set(context.interests)
    match = len(wanted.intersection(interests)) / len(wanted) if wanted else 0.0
    closeness = max(0.0, 1.0 - distance / radius_m)
    learned = (
        SIGNAL_WEIGHT if place.kind in context.more_of
        else -SIGNAL_WEIGHT if place.kind in context.less_of
        else 0.0
    )  # fmt: skip
    return Candidate(
        id=place.id,
        name=place.name,
        category="attraction" if place.category == "attraction" else "food",
        kind=place.kind,
        lat=place.lat,
        lon=place.lon,
        tags={k: v for k, v in place.tags.items() if k in KEEP_TAGS or k.startswith("diet:")},
        also_ids=place.also_ids,
        interest_tags=interests,
        visit_min=Fact[int](
            value=durations.minutes.get(place.kind, durations.default), source=duration_source
        ),
        distance_m=round(distance),
        score=round(INTEREST_WEIGHT * match + NEAR_WEIGHT * closeness + learned, 4),
        source=place.source,
    )
