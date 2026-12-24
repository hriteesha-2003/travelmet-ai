"""Replacing a stop with one of 3 nearby candidates (T-204, ITIN-05).

The alternatives are the planner's own candidates for the trip, saved with its latest
generation (`trip_candidates`). Nothing is searched for or made up here. "Nearby" is
the straight-line distance from the stop. Only places of the same kind are offered (a
sight for a sight, somewhere to eat for a meal), and none already in the plan.
"""

from pydantic import BaseModel

from app.core.db import Document
from app.core.errors import AppError
from app.core.ownership import not_found
from app.core.provenance import Fact, SourceRef
from app.integrations.routing import Point, straight_line_m
from app.modules.itinerary.repository import VersionRepository
from app.modules.itinerary.schemas import (
    Activity,
    Alternative,
    CandidatePool,
    ItineraryVersion,
)
from app.modules.trips.repository import TripRepository
from app.planning.version import MEAL_OF_SLOT

NEARBY = 3


class CandidateRead(Alternative):
    distance_m: Fact[int]  # from the stop being replaced, in a straight line


class CandidateList(BaseModel):
    near: str  # the stop's id
    items: list[CandidateRead]
    # Why the list is empty: no candidates kept (a plan made before T-204), or none left.
    reason: str | None = None


def _distance_source() -> SourceRef:
    return SourceRef(
        type="derived",
        name="Calculated: straight-line distance from the stop",
        status="estimated",
        confidence="low",
    )


def _version(doc: Document) -> ItineraryVersion:
    return ItineraryVersion.model_validate({k: v for k, v in doc.items() if k != "_id"})


def _stop(version: ItineraryVersion, activity_id: str) -> Activity:
    for day in version.days:
        for stop in day.slots:
            if stop.id == activity_id:
                return stop
    raise AppError(404, "activity_not_found", "That stop isn't in this plan.")


def category_of(stop: Activity, pool: CandidatePool) -> str:
    """The stop's kind: from the pool when it was one of its places, else a meal if it
    carries one of the pool's meal prices (ADR 0044's rule)."""
    for alt in pool.places:
        if alt.place.id == stop.place.id:
            return alt.category
    return "food" if any(stop.cost == meal for meal in pool.meals.values()) else "attraction"


def nearby(version: ItineraryVersion, pool: CandidatePool, stop: Activity) -> list[CandidateRead]:
    """The 3 closest unused places of the stop's kind."""
    used = {s.place.id for d in version.days for s in d.slots}
    kind = category_of(stop, pool)
    here = Point(lat=stop.place.lat, lon=stop.place.lon)
    scored = [
        (straight_line_m(here, Point(lat=a.place.lat, lon=a.place.lon)), a)
        for a in pool.places
        if a.category == kind and a.place.id not in used
    ]
    scored.sort(key=lambda pair: pair[0])
    return [
        CandidateRead(
            **alt.model_dump(), distance_m=Fact[int](value=round(m), source=_distance_source())
        )
        for m, alt in scored[:NEARBY]
    ]


async def _current(
    versions: VersionRepository, trips: TripRepository, *, user_id: str, trip_id: str
) -> tuple[Document, ItineraryVersion]:
    trip = await trips.get(user_id=user_id, trip_id=trip_id)
    if trip is None:
        raise not_found("trip")
    vid = trip.get("current_version_id")
    doc = await versions.get(user_id=user_id, version_id=vid) if vid else None
    if doc is None:
        raise not_found("version")
    return trip, _version(doc)


async def list_nearby(
    versions: VersionRepository,
    trips: TripRepository,
    *,
    user_id: str,
    trip_id: str,
    activity_id: str,
) -> CandidateList:
    """`GET /trips/{id}/candidates?near={aid}`, for the trip's current version."""
    _, version = await _current(versions, trips, user_id=user_id, trip_id=trip_id)
    stop = _stop(version, activity_id)
    saved = await versions.candidates(user_id=user_id, trip_id=trip_id)
    if saved is None:
        return CandidateList(near=activity_id, items=[], reason="no_candidates_kept")
    pool = CandidatePool.model_validate({k: v for k, v in saved.items() if k != "_id"})
    items = nearby(version, pool, stop)
    return CandidateList(near=activity_id, items=items, reason=None if items else "none_left")


def replacement(stop: Activity, alt: Alternative, pool: CandidatePool, new_id: str) -> Activity:
    """`alt` in the stop's place: same time and slot, not pinned, the user's note gone
    (it was about the old place). A meal costs the pool's price for its slot."""
    cost = alt.fee if alt.category == "attraction" else pool.meals.get(MEAL_OF_SLOT[stop.slot])
    if cost is None:
        raise AppError(409, "candidate_unpriced", "That place can't be priced right now.")
    return Activity(
        id=new_id,
        slot=stop.slot,
        start=stop.start,
        pinned=False,
        place=alt.place,
        duration_min=alt.duration_min,
        cost=cost,
        why=alt.why,
        leg_from_previous=stop.leg_from_previous,  # relink() works it out again
        links=alt.links,
    )
