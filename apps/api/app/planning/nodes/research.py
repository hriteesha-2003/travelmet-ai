"""Research places (§10.2): OpenStreetMap places around the destination → `candidates`.

Every place gets a typical visit time from the curated durations and a score from
interest match, semantic match, notability and distance from the centre
(app/planning/rules.py, ADR 0072). The best of each category are kept, best first, as
many per trip day as clustering may need.

The semantic match embeds the trip (its style and interests) and each place (its name,
kind and what OpenStreetMap says of it): never the traveller's notes. Without an
embedding model, or when it doesn't answer, places are ranked without it.

The places adapter retries twice itself (ADAPTER_RETRIES). If the places are still
unavailable, or fewer than the Map-only minimums, the job fails `places_unavailable`:
the itinerary cannot be built from data that isn't there.
"""

import logging
import math
import re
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
    DOUBTFUL_WEIGHT,
    EATING_FULL,
    EATING_TAGS,
    FAME_FLOOR,
    FAME_FULL,
    FAME_UNCOUNTED,
    FOOD_PER_DAY,
    INTEREST_WEIGHT,
    MEANING_WEIGHT,
    NEAR_WEIGHT,
    NOTABLE_WEIGHT,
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
    # The map is asked for a square, whose corners reach 1.4 times the radius: a place
    # there may be in the next town, or state, along mountain roads (ADR 0079).
    near = [p for p in result.places if _distance(p, context) <= result.radius_m]
    if sum(p.category == "attraction" for p in near) < MIN_ATTRACTIONS:
        near = result.places
    meaning = await _meaning(deps, context, [p for p in near if p.category in RANKED])
    fame = await _fame(deps, near)

    def ranked(category: str, keep: int) -> list[Candidate]:
        pool = [
            _candidate(
                p,
                context,
                result.radius_m,
                durations,
                duration_source,
                meaning.get(p.id, 0.0),
                fame.get(p.tags.get("wikidata", ""), FAME_UNCOUNTED if fame else None),
            )
            for p in near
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


RANKED = ("attraction", "food")
# What a place's description is made of: its name, kind, and these OpenStreetMap tags.
DESCRIBING_TAGS = (
    "historic",
    "tourism",
    "heritage",
    "cuisine",
    "amenity",
    "building",
    "description",
)


def place_text(place: Place) -> str:
    """A place as the embedding model reads it, e.g. "Victoria Memorial. museum. memorial"."""
    parts = [place.name, place.kind.replace("_", " ")]
    for key in DESCRIBING_TAGS:
        value = place.tags.get(f"{key}:en") or place.tags.get(key)
        if value and value not in ("yes", "no"):
            parts.append(value.replace(";", ", ").replace("_", " "))
    return ". ".join(dict.fromkeys(parts))


def trip_query(context: PlanContext) -> str:
    """The trip as a search query: its style and interests, nothing the traveller wrote."""
    interests = ", ".join(i.replace("_", " ") for i in context.interests) or "sightseeing"
    return f"Places for a {context.style} trip to {context.destination}: {interests}."


async def _meaning(deps: PlanDeps, context: PlanContext, places: list[Place]) -> dict[str, float]:
    """Each place's semantic match to the trip, scaled to 0–1 across these places; empty
    when there is no embedding model or it didn't answer."""
    similarity = deps.services.similarity
    if similarity is None or not places:
        return {}
    found = await similarity.similarity(trip_query(context), {p.id: place_text(p) for p in places})
    if isinstance(found, Unavailable):
        logger.info(
            "ranked_without_meaning", extra={"job_id": deps.job.job_id, "reason": found.reason}
        )
        return {}
    low, high = min(found.values()), max(found.values())
    if high - low < 1e-9:
        return {}
    return {key: (value - low) / (high - low) for key, value in found.items()}


def _distance(place: Place, context: PlanContext) -> float:
    area = context.search
    return distance_km(area.lat, area.lon, place.lat, place.lon) * 1000


MAX_FAME = 200  # items asked about: 4 requests


async def _fame(deps: PlanDeps, places: list[Place]) -> dict[str, int]:
    """ADR 0079: how many languages have a page on each sight with a Wikidata item. Empty
    without the service; a sight it says nothing of counts as before."""
    wiki = deps.services.wiki
    if wiki is None:
        return {}
    qids = [
        p.tags["wikidata"] for p in places if p.category == "attraction" and p.tags.get("wikidata")
    ]
    return await wiki.fame(qids[:MAX_FAME])


# Words a shop front or a visitor's note has, and a place's name doesn't.
_ADVERT = re.compile(
    r"\b(?:rs|inr|rupees?|usd|cheap(?:est)?|best|fancy|blind date|for (?:a )?plate|"
    r"overlooking|views?!|headquarters|discount|offers?)\b|!\s*$",
    re.IGNORECASE,
)
_GENERIC = frozenset(
    "fast food foods stall stalls street small restaurant restaurants resturant cafe café "
    "corner tea shop shops hotel local the a and dhaba canteen snacks bar unnamed".split()
)


def doubtful(name: str) -> bool:
    """A name that is an advert or a note, or only says what kind of place it is."""
    words = re.findall(r"\w+", name.lower())
    return bool(_ADVERT.search(name)) or all(w in _GENERIC for w in words)


def not_for_visitors(tags: dict[str, str]) -> bool:
    """An office, military land or a private place that is tagged as a sight."""
    return (
        bool(tags.get("office"))
        or tags.get("building") == "office"
        or tags.get("landuse") == "military"
        or tags.get("access") in ("no", "private", "military")
    )


def described(tags: dict[str, str]) -> float:
    """How well a place to eat is described, 0–1; 0 for a chain, found in any city."""
    if tags.get("brand"):
        return 0.0
    known = sum(1 for tag in EATING_TAGS if tags.get(tag) or tags.get(f"contact:{tag}"))
    return min(known / EATING_FULL, 1.0)


def notability(tags: dict[str, str], languages: int | None = None) -> float:
    """With a Wikipedia or Wikidata entry, by how many languages have a page (1 when
    that is unknown); ½ when tagged as a sight or heritage; else 0."""
    if tags.get("wikidata") or tags.get("wikipedia"):
        if languages is None:
            return 1.0
        share = min(math.log1p(languages) / math.log1p(FAME_FULL), 1.0)
        return FAME_FLOOR + (1 - FAME_FLOOR) * share
    if tags.get("tourism") == "attraction" or tags.get("heritage"):
        return 0.5
    return 0.0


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
    meaning: float = 0.0,
    languages: int | None = None,
) -> Candidate:
    distance = _distance(place, context)
    interests = interests_of(place.kind, place.tags)
    wanted = set(context.interests)
    match = len(wanted.intersection(interests)) / len(wanted) if wanted else 0.0
    closeness = max(0.0, 1.0 - distance / radius_m)
    known = notability(place.tags, languages)
    if place.category == "food":
        known = max(known, described(place.tags))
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
        score=round(
            INTEREST_WEIGHT * match
            + MEANING_WEIGHT * meaning
            + NOTABLE_WEIGHT * known
            + NEAR_WEIGHT * closeness
            + learned
            - (DOUBTFUL_WEIGHT if doubtful(place.name) or not_for_visitors(place.tags) else 0.0),
            4,
        ),
        source=place.source,
    )
