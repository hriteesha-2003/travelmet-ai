"""T-307 check: one rating changes nothing; two consistent ratings do (PERS-02).

The rules on their own, then through the planning graph's own nodes: the user's stop
ratings are read when the plan's context is loaded, and change how research ranks
places only once two places of a kind are rated the same way.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.feedback.signals import SIGNAL_MIN_PLACES, signals_from
from app.planning.nodes.context import load_context
from app.planning.nodes.research import research_places
from app.planning.rules import SIGNAL_WEIGHT
from app.planning.state import Candidate, PlanState
from tests.unit.feedback_fakes import FakeRatings
from tests.unit.planning_fakes import FakePlaces, World, filler, place, places_result

AT = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


def rated(
    place_id: str,
    kind: str | None,
    rating: str,
    *,
    name: str = "A place",
    reason: str | None = None,
    minutes: int = 0,
    version: str = "v1",
) -> dict[str, Any]:
    return {
        "target": {"type": "activity", "id": f"act_{place_id[-4:]}", "version_id": version},
        "trip_id": "t1",
        "rating": rating,
        "reason": reason,
        "place": {"id": place_id, "name": name, "kind": kind},
        "updated_at": AT + timedelta(minutes=minutes),
    }


# --- The rules ------------------------------------------------------------------------


def test_two_places_of_a_kind_rated_the_same_way_teach_one_signal() -> None:
    assert SIGNAL_MIN_PLACES == 2
    one = signals_from([rated("osm:node/1", "museum", "up", name="Albert Hall Museum")])
    assert (one.more_of, one.less_of) == ([], [])
    (museum,) = one.kinds
    assert (museum.kind, museum.direction, museum.up) == ("museum", None, ["Albert Hall Museum"])

    two = signals_from([
        rated("osm:node/1", "museum", "up", name="Albert Hall Museum"),
        rated("osm:node/2", "museum", "up", name="City Palace Museum", minutes=1),
        rated("osm:node/3", "marketplace", "down"),
        rated("osm:node/4", "marketplace", "down"),
    ])  # fmt: skip
    assert (two.more_of, two.less_of) == (["museum"], ["marketplace"])
    assert two.kinds[1].up == ["City Palace Museum", "Albert Hall Museum"]  # newest first


def test_ratings_that_disagree_teach_nothing() -> None:
    signals = signals_from([
        rated("osm:node/1", "fort", "down"),
        rated("osm:node/2", "fort", "down"),
        rated("osm:node/3", "fort", "up"),
    ])  # fmt: skip
    assert (signals.more_of, signals.less_of) == ([], [])
    assert signals.kinds[0].direction is None


def test_a_place_counts_once_by_its_newest_rating() -> None:
    # The same fort in two versions of the plan is still one fort.
    same = signals_from([
        rated("osm:node/1", "fort", "down", version="v1"),
        rated("osm:node/1", "fort", "down", version="v2", minutes=1),
    ])  # fmt: skip
    assert same.less_of == []
    changed = signals_from([
        rated("osm:node/1", "fort", "up", minutes=5),  # changed their mind: now up
        rated("osm:node/1", "fort", "down"),
        rated("osm:node/2", "fort", "up"),
    ])  # fmt: skip
    assert changed.more_of == ["fort"]


def test_only_ratings_about_the_place_itself_count() -> None:
    for reason in ("too_far", "too_expensive", "wrong_information"):
        signals = signals_from([
            rated("osm:node/1", "park", "down", reason=reason),
            rated("osm:node/2", "park", "down", reason=reason),
        ])  # fmt: skip
        assert (signals.less_of, signals.kinds) == ([], [])
    value = signals_from([
        rated("osm:node/1", "cafe", "up", reason="good_value"),
        rated("osm:node/2", "cafe", "up", reason="good_value"),
    ])  # fmt: skip
    assert value.more_of == []
    interest = signals_from([
        rated("osm:node/1", "park", "down", reason="not_my_interest"),
        rated("osm:node/2", "park", "down"),
    ])  # fmt: skip
    assert interest.less_of == ["park"]


def test_ratings_without_a_kind_or_of_other_things_are_ignored() -> None:
    plan = {**rated("osm:node/9", None, "down"), "target": {"type": "itinerary", "id": "v1"}}
    signals = signals_from(
        [rated("osm:node/1", None, "down"), rated("osm:node/2", None, "down"), plan]
    )
    assert signals.kinds == []


# --- Through the planning graph ------------------------------------------------------


def researched(world: World) -> tuple[PlanState, list[Candidate]]:
    async def run() -> PlanState:
        state: PlanState = {}
        state.update(await load_context(state, world.runtime()))
        state.update(await research_places(state, world.runtime()))
        return state

    state = asyncio.run(run())
    candidates = state["candidates"]
    return state, [*candidates.attractions, *candidates.food]


def with_ratings(*ratings: dict[str, Any]) -> World:
    store = FakeRatings()
    for r in ratings:
        store.docs[("seed", str(len(store.docs)))] = {**r, "_id": str(len(store.docs))}
    world = World(feedback=store)
    owner = world.trip["user_id"]
    store.docs = {(owner, key): doc for (_, key), doc in store.docs.items()}
    return world


def scores(found: list[Candidate]) -> dict[str, float]:
    return {c.name: c.score for c in found}


def test_one_rating_changes_nothing_and_two_consistent_ratings_do() -> None:
    _, baseline = researched(World())
    hawa = scores(baseline)["Hawa Mahal"]  # a palace

    one_state, one = researched(with_ratings(rated("osm:node/77", "palace", "down")))
    assert (one_state["context"].more_of, one_state["context"].less_of) == ([], [])
    assert [(c.id, c.score) for c in one] == [(c.id, c.score) for c in baseline]

    two_state, two = researched(
        with_ratings(
            rated("osm:node/77", "palace", "down", name="City Palace"),
            rated("osm:node/78", "palace", "down", name="Jal Mahal"),
        )
    )
    assert two_state["context"].less_of == ["palace"]
    assert scores(two)["Hawa Mahal"] == round(hawa - SIGNAL_WEIGHT, 4)
    names = [c.name for c in two]
    assert names.index("Amber Fort") < names.index("Hawa Mahal")  # it was second, now behind
    assert [c.name for c in baseline].index("Hawa Mahal") < [c.name for c in baseline].index(
        "Amber Fort"
    )
    # Only palaces moved: every other place kept its score.
    others = {n: s for n, s in scores(two).items() if n != "Hawa Mahal"}
    assert others == {n: s for n, s in scores(baseline).items() if n != "Hawa Mahal"}


def test_two_places_liked_lift_their_kind_past_a_place_of_similar_merit() -> None:
    # A museum in the centre trails a fort far out (history is one of the trip's
    # interests; culture isn't), until two museums are liked.
    museum = place("osm:node/1", "Albert Hall Museum", "museum", tags={"museum": "art"})
    fort = place("osm:node/2", "Old Fort", "fort", lat=26.9124 + 0.08)  # ~8.9 km out
    nearby = [museum, fort, *filler("attraction", 15), *filler("food", 15, start=5000)]
    found = places_result(nearby)

    def order(world: World) -> list[str]:
        return [c.name for c in researched(world)[1]]

    before = order(World(places=FakePlaces(found)))
    liked = with_ratings(
        rated("osm:node/77", "museum", "up", name="City Palace Museum"),
        rated("osm:node/78", "museum", "up", name="Anokhi Museum"),
    )
    liked.places = FakePlaces(found)
    after = order(liked)
    assert before.index("Old Fort") < before.index("Albert Hall Museum")
    assert after.index("Albert Hall Museum") < after.index("Old Fort")


def test_another_users_ratings_teach_this_plan_nothing() -> None:
    store = FakeRatings()
    for n, place_id in enumerate(("osm:node/77", "osm:node/78")):
        store.docs[("someone-else", str(n))] = {**rated(place_id, "palace", "down"), "_id": str(n)}
    _, baseline = researched(World())
    state, found = researched(World(feedback=store))
    assert state["context"].less_of == []
    assert [(c.id, c.score) for c in found] == [(c.id, c.score) for c in baseline]
