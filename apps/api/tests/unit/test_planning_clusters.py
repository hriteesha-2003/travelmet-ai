"""Cluster into days (T-122, §10.2): one group of nearby candidates per trip day.

The T-122 check: no day exceeds its pace limits, and the fixture's neighbourhoods come
out as tight days. The fake router (planning_fakes.FakeRouting) answers as OSRM would:
road distance is the straight line × 1.25, driven at 25 km/h.
"""

import asyncio
import math
import random
from itertools import combinations, pairwise
from typing import Any

import pytest

from app.core.provenance import Fact, unavailable
from app.integrations.places import Place
from app.integrations.routing import Point, straight_line_m, travel_minutes
from app.modules.trips.options import Pace, Transport
from app.planning.nodes.clusters import NODE, cluster_days, fits_the_day, k_medoids, suggest
from app.planning.nodes.context import load_context
from app.planning.nodes.research import research_places
from app.planning.rules import PACE_RULES, leg_mode
from app.planning.state import Candidate, PlanState
from tests.unit.planning_fakes import (
    CENTRE,
    FakePlaces,
    FakeRouting,
    World,
    enough_places,
    filler,
    place,
    places_result,
    trip_doc,
)

PACES: tuple[Pace, ...] = ("relaxed", "balanced", "packed")
TRANSPORTS: tuple[Transport, ...] = ("walking", "public_transit", "taxi", "mixed")

# Three neighbourhoods about 4 km apart, of unequal size: sights on a 100 m grid and
# eight places to eat just south of them. A place's id says where it is.
AREAS = {
    "west": (CENTRE[0], CENTRE[1] - 0.04),
    "middle": CENTRE,
    "east": (CENTRE[0], CENTRE[1] + 0.04),
}
SIGHTS = {"west": 16, "middle": 14, "east": 12}
KINDS = ("monument", "palace", "museum", "place_of_worship", "viewpoint", "fort", "garden")


def neighbourhoods(kinds: tuple[str, ...] = KINDS) -> list[Place]:
    places = []
    for a, (name, (lat, lon)) in enumerate(AREAS.items()):
        base = (a + 1) * 10_000
        for i in range(SIGHTS[name]):
            lat_i, lon_i = lat + 0.001 * (i % 4), lon + 0.001 * (i // 4)
            sight = place(f"osm:node/{base + i}", f"{name} {i}", kinds[i % len(kinds)])
            places.append(sight.model_copy(update={"lat": lat_i, "lon": lon_i}))
        for i in range(8):
            lat_i, lon_i = lat - 0.001 * (1 + i % 2), lon + 0.001 * (i // 2)
            food = place(f"osm:node/{base + 500 + i}", f"{name} food {i}", "restaurant")
            places.append(food.model_copy(update={"category": "food", "lat": lat_i, "lon": lon_i}))
    return places


def area(place_id: str) -> str:
    return list(AREAS)[int(place_id.rsplit("/", 1)[1]) // 10_000 - 1]


def town(places: list[Place] | None = None, **trip: Any) -> World:
    return World(
        trip=trip_doc(**trip), places=FakePlaces(places_result(places or neighbourhoods()))
    )


def clustered(world: World) -> PlanState:
    state: PlanState = {}
    for node in (load_context, research_places, cluster_days):
        state.update(asyncio.run(node(state, world.runtime())))
    return state


def spread_m(state: PlanState, ids: list[str]) -> float:
    """The largest straight-line distance between any two of these places."""
    candidates = state["candidates"]
    at = {c.id: Point(lat=c.lat, lon=c.lon) for c in candidates.attractions + candidates.food}
    return max((straight_line_m(at[a], at[b]) for a, b in combinations(ids, 2)), default=0.0)


# --- The T-122 check -----------------------------------------------------------------


@pytest.mark.parametrize("pace", PACES)
def test_each_neighbourhood_becomes_one_tight_day(pace: Pace) -> None:
    state = clustered(town(pace=pace))
    clusters = state["clusters"]

    assert [d.day for d in clusters.days] == [1, 2, 3]
    assert [d.date for d in clusters.days] == state["context"].dates
    areas = [sorted({area(i) for i in d.attractions + d.food}) for d in clusters.days]
    # One neighbourhood a day; the day with the best sight (nearest the centre) first.
    assert areas == [["middle"], ["west"], ["east"]]
    for day in clusters.days:  # a few hundred metres across; the areas are 4 km apart
        assert spread_m(state, day.attractions + day.food) < 700
    # West's 16 sights stay together rather than being split to even out the days.
    # Each day offers its best 12 and its 6 nearest places to eat (§10.5).
    assert [(len(d.attractions), len(d.food)) for d in clusters.days] == [(12, 6)] * 3
    west = [c.id for c in state["candidates"].attractions if area(c.id) == "west"]
    assert clusters.days[1].attractions == west[:12]


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("pace", PACES)
@pytest.mark.parametrize("places", ["neighbourhoods", "a street"])
def test_no_day_exceeds_its_pace(pace: Pace, transport: Transport, places: str) -> None:
    """Checked again from the candidates and the router, not from the node's totals."""
    world = town(neighbourhoods() if places == "neighbourhoods" else enough_places())
    world.trip.update(pace=pace, transport=transport)
    state = clustered(world)
    rules, pool = PACE_RULES[pace], state["candidates"].attractions
    index = {c.id: n for n, c in enumerate(pool)}
    matrix = asyncio.run(FakeRouting().matrix([Point(lat=c.lat, lon=c.lon) for c in pool]))

    for day in state["clusters"].days:
        stops = [index[i] for i in day.suggested]
        legs = [
            travel_minutes(
                matrix.distance_m[a][b],
                matrix.duration_s[a][b],
                leg_mode(transport, matrix.distance_m[a][b]),
            )
            for a, b in pairwise(stops)
        ]
        visit = sum(pool[i].visit_min.value or 0 for i in stops)
        travel = math.ceil(sum(legs))
        assert 1 <= len(stops) <= rules.max_activities
        assert len(set(stops)) == len(stops) and set(day.suggested) <= set(day.attractions)
        assert (day.visit_min, day.travel_min) == (visit, travel)
        assert visit + travel <= rules.max_activity_min
        assert 100 * travel <= 30 * (visit + travel)  # the critic's travel warning (§10.4)
        assert all(leg <= 60 for leg in legs)


@pytest.mark.parametrize(
    ("kind", "stops"),
    [
        ("monument", {"relaxed": 3, "balanced": 4, "packed": 6}),  # the stop count binds
        ("fort", {"relaxed": 1, "balanced": 1, "packed": 2}),  # time binds: 150 min each
    ],
)
def test_a_day_holds_as_much_as_its_pace_allows(kind: str, stops: dict[Pace, int]) -> None:
    for pace, expected in stops.items():
        state = clustered(town(neighbourhoods(kinds=(kind,)), pace=pace))
        assert [len(d.suggested) for d in state["clusters"].days] == [expected] * 3, pace


def test_each_place_is_offered_on_one_day_only() -> None:
    state = clustered(World())  # 34 sights along one street, 30 places to eat
    days = state["clusters"].days

    sights = [i for d in days for i in d.attractions]
    food = [i for d in days for i in d.food]
    assert len(sights) == len(set(sights)) == 34  # every day 12 or fewer
    assert len(food) == len(set(food)) == 18
    assert all(len(d.attractions) <= 12 and len(d.food) == 6 for d in days)


def test_a_routing_failure_falls_back_to_straight_lines() -> None:
    """§10.2: OSRM failure falls back to straight-line distance (labelled); continue."""
    world = town()
    world.routing = FakeRouting(down=True)
    state = clustered(world)
    clusters = state["clusters"]

    assert clusters.approximate
    source = clusters.travel_source
    assert (source.type, source.name, source.confidence, source.reason) == (
        "derived",
        "Straight-line estimate",
        "low",
        "routing_unavailable",
    )
    areas = [sorted({area(i) for i in d.attractions}) for d in clusters.days]
    assert areas == [["middle"], ["west"], ["east"]]
    done = world.progress.of(NODE)[-1]
    assert done.message == "Grouped into 3 days (travel times are estimates)"
    assert done.data == {"places": 54, "days": 3, "approximate": True}


def test_progress_and_travel_source() -> None:
    world = town()
    clusters = clustered(world)["clusters"]

    assert not clusters.approximate
    assert (clusters.travel_source.name, clusters.travel_source.type) == ("OSRM", "api_live")
    started, done = world.progress.of(NODE)
    assert (started.event, started.message) == ("started", "Grouping nearby places into days")
    assert (done.event, done.message) == ("completed", "Grouped into 3 days")
    assert done.data == {"places": 54, "days": 3, "approximate": False}


def test_the_router_gets_the_best_hundred_sights() -> None:
    """OSRM's table takes 100 places; a week's pool (20 a day) is larger."""
    first, second = filler("attraction", 75), filler("attraction", 75, start=3000)
    places = [*first, *second, *filler("food", 30, start=5000)]
    world = town(places, days=7, end_date="2027-01-20")
    state = clustered(world)

    pool = state["candidates"].attractions
    assert len(pool) == 140
    # The pool's table first, then one per day for its offered places (T-124).
    assert world.routing.calls[0] == [Point(lat=c.lat, lon=c.lon) for c in pool[:100]]
    assert len(world.routing.calls) == 1 + 7
    days = state["clusters"].days
    assert [d.day for d in days] == list(range(1, 8))
    assert all(d.attractions and d.suggested for d in days)


def test_each_day_keeps_a_road_table_of_its_own_places() -> None:
    """What the critic and the budget measure legs with, so validate calls no service."""
    world = town()
    state = clustered(world)
    places = {c.id: c for c in [*state["candidates"].attractions, *state["candidates"].food]}

    for n, day in enumerate(state["clusters"].days, start=1):
        assert day.routes.ids == day.attractions + day.food
        size = len(day.routes.ids)
        assert len(day.routes.matrix.distance_m) == size
        assert all(len(row) == size for row in day.routes.matrix.duration_s)
        points = [Point(lat=places[i].lat, lon=places[i].lon) for i in day.routes.ids]
        assert world.routing.calls[n] == points


def test_a_one_day_trip_offers_the_best_sights() -> None:
    state = clustered(town(days=1, end_date="2027-01-14"))
    (day,) = state["clusters"].days

    assert day.attractions == [c.id for c in state["candidates"].attractions[:12]]
    assert len(day.food) == 6 and day.suggested


def test_clustering_ignores_the_order_places_arrive_in() -> None:
    first = clustered(town())["clusters"]
    shuffled = neighbourhoods()
    random.Random(7).shuffle(shuffled)

    assert clustered(town(shuffled))["clusters"] == first


# --- k-medoids -------------------------------------------------------------------------


def line(*xs: int) -> list[list[float]]:
    return [[abs(a - b) for b in xs] for a in xs]


def test_k_medoids_keeps_natural_groups_whole() -> None:
    assert k_medoids(line(0, 1, 2, 3, 4, 5, 100, 101), 2, least=2) == [
        [0, 1, 2, 3, 4, 5],
        [6, 7],
    ]


def test_a_small_group_takes_its_nearest_places() -> None:
    # Two places short: it takes 4 and 5 (nearest), not the far end of the other group.
    assert k_medoids(line(0, 1, 2, 3, 4, 5, 100, 101), 2, least=4) == [[0, 1, 2, 3], [4, 5, 6, 7]]


def test_a_short_group_takes_a_neighbours_place() -> None:
    """A (0–4) is far from B (5–7) and C (8, 9), which are 10 apart. C is one short and
    B has none to spare: B gives C a place and takes one of A's, rather than C taking
    one of A's, 150 away."""
    group = [0] * 5 + [1] * 3 + [2] * 2
    gap = {(0, 1): 100.0, (1, 2): 10.0, (0, 2): 150.0}

    def between(i: int, j: int) -> float:
        g, h = sorted((group[i], group[j]))
        return 0.0 if i == j else 1.0 if g == h else gap[g, h]

    cost = [[between(i, j) for j in range(10)] for i in range(10)]
    assert sorted(k_medoids(cost, 3, least=3)) == [[0, 2, 3, 4], [1, 5, 7], [6, 8, 9]]


def test_k_medoids_edge_cases() -> None:
    assert k_medoids(line(5, 1, 9), 5, least=3) == [[0], [1], [2], [], []]  # more days
    assert k_medoids([], 2, least=3) == [[], []]
    assert k_medoids(line(1, 2, 3), 1, least=12) == [[0, 1, 2]]


# --- Fitting a day ---------------------------------------------------------------------


def sights(*visits: int | None) -> list[Candidate]:
    source = place("osm:node/1", "x", "monument").source
    return [
        Candidate(
            id=f"osm:node/{n}",
            name=f"Sight {n}",
            category="attraction",
            kind="monument",
            lat=CENTRE[0],
            lon=CENTRE[1],
            tags={},
            also_ids=[],
            interest_tags=[],
            visit_min=Fact[int](
                value=v, source=source if v is not None else unavailable("Visit time", "no_data")
            ),
            distance_m=0,
            score=0.5,
            source=source,
        )
        for n, v in enumerate(visits)
    ]


def apart(n: int, minutes: float) -> list[list[float]]:
    return [[0.0 if i == j else minutes for j in range(n)] for i in range(n)]


@pytest.mark.parametrize(("pace", "count"), [("relaxed", 3), ("balanced", 4), ("packed", 5)])
def test_suggest_stops_at_the_pace_count(pace: Pace, count: int) -> None:
    route = suggest([0, 1, 2, 3, 4], sights(30, 30, 30, 30, 30), apart(5, 1), PACE_RULES[pace])
    assert route == list(range(count))


@pytest.mark.parametrize(("pace", "count"), [("balanced", 1), ("packed", 2)])
def test_suggest_stops_at_the_pace_minutes(pace: Pace, count: int) -> None:
    # 150 + 1 + 150 = 301 minutes: over balanced's 300, within packed's 420.
    route = suggest([0, 1, 2], sights(150, 150, 150), apart(3, 1), PACE_RULES[pace])
    assert len(route) == count


@pytest.mark.parametrize(("leg", "count"), [(51, 2), (52, 1)])
def test_suggest_keeps_travel_within_30_percent(leg: int, count: int) -> None:
    # 51 of 171 minutes is 29.8% travel; 52 of 172 is 30.2%.
    route = suggest([0, 1], sights(60, 60), apart(2, leg), PACE_RULES["packed"])
    assert len(route) == count


@pytest.mark.parametrize(("leg", "count"), [(60, 2), (61, 1)])
def test_suggest_avoids_legs_over_an_hour(leg: int, count: int) -> None:
    route = suggest([0, 1], sights(150, 150), apart(2, leg), PACE_RULES["packed"])
    assert len(route) == count


def test_suggest_inserts_each_stop_where_it_costs_least() -> None:
    xs = [0, 2, 1]  # the third place lies between the first two
    minutes = [[10.0 * abs(a - b) for b in xs] for a in xs]
    route = suggest([0, 1, 2], sights(30, 30, 30), minutes, PACE_RULES["balanced"])
    assert route in ([0, 2, 1], [1, 2, 0])  # in line order: 20 minutes, not 30


def test_suggest_skips_what_does_not_fit_and_goes_on() -> None:
    minutes = apart(4, 5)
    for other in (0, 2, 3):  # place 1 is 70 minutes from everything
        minutes[1][other] = minutes[other][1] = 70
    pool = sights(30, 30, None, 30)  # place 2 has no known visit time
    assert sorted(suggest([0, 1, 2, 3], pool, minutes, PACE_RULES["balanced"])) == [0, 3]


def test_fits_the_day_at_the_limits() -> None:
    balanced = PACE_RULES["balanced"]  # 300 minutes
    assert fits_the_day(210, 90, 30, balanced)  # 300 minutes, 30% travel
    assert not fits_the_day(211, 90, 30, balanced)  # 301 minutes
    assert not fits_the_day(209, 90, 30, balanced)  # 30.1% travel
    assert fits_the_day(140, 60, 60, balanced)
    assert not fits_the_day(140, 60, 60.5, balanced)  # one leg over an hour


@pytest.mark.parametrize(
    ("transport", "metres", "mode"),
    [
        ("walking", 5000, "walk"),
        ("mixed", 1500, "walk"),  # §8.5: up to 1.5 km is walked
        ("mixed", 1501, "taxi"),
        ("taxi", 1501, "taxi"),
        ("public_transit", 1500, "walk"),
        ("public_transit", 1501, "transit"),
    ],
)
def test_leg_mode(transport: Transport, metres: float, mode: str) -> None:
    assert leg_mode(transport, metres) == mode
