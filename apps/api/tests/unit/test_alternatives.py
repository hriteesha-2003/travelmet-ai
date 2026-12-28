"""T-204 check: replace a stop with one of 3 nearby candidates; the alternatives come
from the planner's candidates only (ITIN-05).

The pool is built by hand around the Jaipur fixture: sights at known distances from
Amber Fort (act_01), one already in the plan, and a place to eat.
"""

import asyncio
from typing import Any

import pytest

from app.core.db import Document
from app.core.errors import AppError
from app.core.provenance import Fact, SourceRef
from app.modules.itinerary import alternatives
from app.modules.itinerary.edits import ReplaceActivity
from app.modules.itinerary.schemas import Alternative, CandidatePool, Money, Place, Why
from app.modules.itinerary.service import edit_activity
from tests.unit.test_activity_edits import TRIP, FakeDatasets, add, line, read, stops
from tests.unit.test_versioning import ASHA, NOW, FakeTrips, FakeVersions

OSM = SourceRef(type="osm", name="OpenStreetMap", status="verified")
INDEX = SourceRef(type="cost_index", name="Travelmet cost index — Jaipur", status="estimated")
TEMPLATE = SourceRef(type="derived", name="Travelmet template", status="estimated")
AMBER = (26.9855, 75.8513)


def flat(minor: int) -> Money:
    return Money(low_minor=minor, typical_minor=minor, high_minor=minor, currency="INR")


def alt(
    pid: str, name: str, north_km: float, *, food: bool = False, fee: int = 10000
) -> Alternative:
    lat, lon = AMBER[0] + north_km / 111.0, AMBER[1]
    return Alternative(
        place=Place(id=pid, name=Fact[str](value=name, source=OSM), lat=lat, lon=lon),
        category="food" if food else "attraction",
        duration_min=Fact[int](value=60, source=INDEX),
        fee=None if food else Fact[Money](value=flat(fee), source=INDEX),
        why=Why(value="Fits your interest in history", tag="history", source=TEMPLATE),
    )  # fmt: skip


def price(minor: int) -> Fact[Money]:
    money = Money(low_minor=minor // 2, typical_minor=minor, high_minor=minor * 2, currency="INR")
    return Fact[Money](value=money, source=INDEX)


POOL = CandidatePool(
    trip_id="t1",
    user_id=ASHA,
    job_id="j1",
    places=[
        alt("osm:way/2001", "Jaigarh Fort", 1.0),
        alt("osm:way/2002", "Nahargarh Fort", 3.0, fee=20000),
        alt("osm:way/2003", "Panna Meena ka Kund", 0.5),
        alt("osm:way/2004", "Galta Ji", 9.0),  # fourth closest: not offered
        alt("osm:way/1003", "Hawa Mahal", 0.2),  # already in the plan
        alt("osm:node/3001", "Amber cafe", 0.1, food=True),  # not a sight
    ],
    meals={"breakfast": price(20000), "lunch": price(60000), "dinner": price(80000)},
    saved_at=NOW,
)


class PoolVersions(FakeVersions):
    def __init__(self, pool: CandidatePool | None = POOL) -> None:
        super().__init__()
        self.pool: Document | None = pool.model_dump(mode="json") if pool else None

    async def candidates(self, *, user_id: str, trip_id: str) -> Document | None:
        return self.pool if self.pool and self.pool["user_id"] == user_id else None


@pytest.fixture
def versions() -> PoolVersions:
    return PoolVersions()


@pytest.fixture
def trips() -> FakeTrips:
    fake = FakeTrips()
    fake.trip |= TRIP
    return fake


def offered(
    versions: FakeVersions, trips: FakeTrips, near: str = "act_01", user: str = ASHA
) -> Any:
    return asyncio.run(alternatives.list_nearby(versions, trips, user_id=user, trip_id="t1",  # type: ignore[arg-type]
                                                activity_id=near))  # fmt: skip


def replace(
    versions: FakeVersions, trips: FakeTrips, vid: str, place_id: str, near: str = "act_01"
) -> Any:
    return asyncio.run(edit_activity(
        versions, trips, FakeDatasets(),  # type: ignore[arg-type]
        user_id=ASHA, role="user", version_id=vid, activity_id=near,
        edit=ReplaceActivity(action="replace", place_id=place_id, revision=0), now=NOW,
    ))  # fmt: skip


def test_three_nearest_unused_places_of_the_same_kind_are_offered(
    versions: PoolVersions, trips: FakeTrips
) -> None:
    add(versions, trips)
    found = offered(versions, trips)
    names = [c.place.name.value for c in found.items]
    assert names == ["Panna Meena ka Kund", "Jaigarh Fort", "Nahargarh Fort"]
    assert [c.distance_m.value for c in found.items] == sorted(
        c.distance_m.value for c in found.items
    )
    assert all(c.distance_m.source.type == "derived" for c in found.items)
    pool_ids = {a.place.id for a in POOL.places}
    assert {c.place.id for c in found.items} <= pool_ids  # from the candidates only


def test_a_meal_is_offered_places_to_eat(versions: PoolVersions, trips: FakeTrips) -> None:
    vid = add(versions, trips)
    versions.docs[vid]["days"][0]["slots"][1]["cost"] = POOL.meals["lunch"].model_dump(mode="json")
    found = offered(versions, trips, near="act_02")
    assert [c.place.name.value for c in found.items] == ["Amber cafe"]


def test_replacing_swaps_the_place_keeps_the_time_and_recosts(
    versions: PoolVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    before = read(versions, vid)
    after = replace(versions, trips, vid, "osm:way/2002")
    new = after.days[0].slots[0]
    assert new.place.name.value == "Nahargarh Fort" and new.id not in stops(before)
    assert (new.start, new.slot, new.pinned) == ("09:30", "morning", False)
    assert new.why.source.type == "derived"
    # Amber Fort's ₹500 became Nahargarh's ₹200, for 2 travellers.
    assert line(after, "activities") == line(before, "activities") - (50000 - 20000) * 2
    nxt = after.days[0].slots[1]
    assert (
        nxt.leg_from_previous is not None
        and nxt.leg_from_previous.km.source.reason == "edited_stop_order"
    )


@pytest.mark.parametrize(
    ("place_id", "why"),
    [
        ("osm:way/2004", "the fourth closest"),
        ("osm:way/1003", "already in the plan"),
        ("osm:node/3001", "a place to eat for a sight"),
        ("osm:way/9999", "not a candidate at all"),
    ],
)
def test_only_an_offered_candidate_can_be_chosen(
    versions: PoolVersions, trips: FakeTrips, place_id: str, why: str
) -> None:
    vid = add(versions, trips)
    with pytest.raises(AppError) as caught:
        replace(versions, trips, vid, place_id)
    assert caught.value.code == "not_a_candidate", why


def test_a_plan_with_no_candidates_kept_says_so(trips: FakeTrips) -> None:
    versions = PoolVersions(pool=None)
    vid = add(versions, trips)
    assert offered(versions, trips).reason == "no_candidates_kept"
    with pytest.raises(AppError) as caught:
        replace(versions, trips, vid, "osm:way/2001")
    assert caught.value.code == "no_candidates_kept"


def test_someone_elses_trip_or_stop_is_not_found(versions: PoolVersions, trips: FakeTrips) -> None:
    add(versions, trips)
    with pytest.raises(AppError) as other:
        offered(versions, trips, user="u-ravi")
    assert other.value.status_code == 404
    with pytest.raises(AppError) as missing:
        offered(versions, trips, near="act_99")
    assert missing.value.code == "activity_not_found"
