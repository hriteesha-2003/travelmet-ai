"""The planning graph's first nodes, one at a time, with fakes (T-121, §10.2).

Each node is called as LangGraph calls it: the state so far and a `Runtime` whose
context holds the services and the job. Curated values are the real Jaipur dataset.
"""

import asyncio
from collections import Counter
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from langgraph.runtime import Runtime

from app.core.provenance import Fact
from app.integrations.base import Unavailable
from app.integrations.places import PlacesResult
from app.integrations.weather import DayWeather, WeatherResult, climate_source
from app.integrations.weather import unavailable as no_weather
from app.modules.destinations.dataset import Durations
from app.modules.itinerary.schemas import Money
from app.modules.trips.options import Currency
from app.planning.deps import FAILED, PlanDeps
from app.planning.nodes.context import COVERAGE_INSUFFICIENT, TRIP_INVALID, load_context
from app.planning.nodes.costs import NO_COST_DATA, NO_FEE_DATA, estimate_costs, to_minor
from app.planning.nodes.research import TOO_FEW, UNAVAILABLE, research_places
from app.planning.nodes.weather import fetch_weather, summary
from app.planning.rules import PACE_RULES
from app.planning.state import FareRule, PlanState, SearchArea
from app.planning.workflow import PlanningFailed
from tests.unit.planning_fakes import (
    JAIPUR,
    NOW,
    FakeDatasets,
    FakePlaces,
    FakeRates,
    FakeTrips,
    FakeWeather,
    World,
    all_unavailable,
    enough_places,
    filler,
    forecast,
    place,
    places_result,
    trip_doc,
)

Node = Callable[[PlanState, Runtime[PlanDeps]], Coroutine[Any, Any, PlanState]]
MAP_ONLY = {"slug": None, "tier": "map_only", "name": "Udaipur", "lat": 24.58, "lon": 73.71}


def run(world: World, node: Node, state: PlanState | None = None) -> PlanState:
    return asyncio.run(node(state or {}, world.runtime()))


def fails(world: World, node: Node, state: PlanState | None = None) -> PlanningFailed:
    with pytest.raises(PlanningFailed) as caught:
        run(world, node, state)
    return caught.value


def through(world: World, *nodes: Node) -> PlanState:
    state: PlanState = {}
    for node in nodes:
        state.update(run(world, node, state))
    return state


def money(low: int, typical: int, high: int, currency: Currency = "INR") -> Money:
    return Money(low_minor=low, typical_minor=typical, high_minor=high, currency=currency)


# --- load_context ------------------------------------------------------------------


def test_curated_trip_is_planned_in_its_datasets_area() -> None:
    world = World()
    context = run(world, load_context)["context"]

    assert context.trip_id == str(world.trip["_id"])
    assert (context.destination, context.tier, context.dataset_slug) == (
        "Jaipur",
        "curated",
        "jaipur",
    )
    # The dataset's centre and radius, not the geocoded point: the area the prices cover.
    assert context.search == SearchArea(lat=26.9124, lon=75.7873, radius_m=10_000)
    assert context.dates == [date(2027, 1, 14), date(2027, 1, 15), date(2027, 1, 16)]
    assert context.rules == PACE_RULES["balanced"]
    assert context.costs_available is True
    assert (context.budget_minor, context.currency) == (4_000_000, "INR")
    assert (context.travellers, context.stay_tier, context.interests) == (
        2,
        "mid_range",
        ["history", "food"],
    )
    assert world.progress.kinds() == [("load_context", "started"), ("load_context", "completed")]
    done = world.progress.events[-1]
    assert (done.message, done.data) == (
        "Planning 3 days in Jaipur",
        {"days": 3, "tier": "curated"},
    )


@pytest.mark.parametrize("tier", ["map_only", "unchecked"])
def test_other_trips_search_around_the_trip_without_prices(tier: str) -> None:
    world = World(trip=trip_doc(destination={**MAP_ONLY, "tier": tier}))
    context = run(world, load_context)["context"]

    assert context.search == SearchArea(lat=24.58, lon=73.71, radius_m=10_000)
    assert (context.dataset_slug, context.costs_available) == (None, False)


@pytest.mark.parametrize("pace", ["relaxed", "balanced", "packed"])
def test_pace_picks_the_rules(pace: str) -> None:
    context = run(World(trip=trip_doc(pace=pace)), load_context)["context"]
    assert context.rules == PACE_RULES[pace]  # type: ignore[index]


def test_one_day_trip() -> None:
    world = World(trip=trip_doc(days=1, end_date="2027-01-14"))
    assert run(world, load_context)["context"].dates == [date(2027, 1, 14)]
    assert world.progress.events[-1].message == "Planning 1 day in Jaipur"


def test_insufficient_coverage_is_refused() -> None:
    world = World(trip=trip_doc(destination={**MAP_ONLY, "tier": "insufficient"}))
    failure = fails(world, load_context)

    assert (failure.code, failure.message) == ("coverage_insufficient", COVERAGE_INSUFFICIENT)
    assert world.progress.kinds() == [("load_context", "started"), ("load_context", "failed")]
    assert world.progress.events[-1].data == {"code": "coverage_insufficient"}


@pytest.mark.parametrize(
    "case",
    ["missing", "someone_elses", "unreadable", "dates_disagree"],
)
def test_a_trip_that_cannot_be_read_fails_trip_invalid(case: str) -> None:
    world = World()
    if case == "missing":
        world.trips = FakeTrips()
    elif case == "someone_elses":
        world.trips = FakeTrips(trip_doc(_id=world.trip["_id"], user_id="another-user"))
    elif case == "unreadable":
        world.trip = trip_doc(pace="sprint")
    else:
        world.trip = trip_doc(end_date="2027-01-20")
    failure = fails(world, load_context)

    assert (failure.code, failure.message) == ("trip_invalid", TRIP_INVALID)
    assert world.progress.events[-1].event == "failed"
    assert world.progress.events[-1].data == {"code": "trip_invalid"}


@pytest.mark.parametrize("dataset", ["gone", "audit_withdrawn"])
def test_curated_trip_whose_dataset_is_gone_is_planned_without_it(
    dataset: str, caplog: pytest.LogCaptureFixture
) -> None:
    pending = JAIPUR.model_copy(
        update={"audit": JAIPUR.audit.model_copy(update={"status": "pending"})}
    )
    world = World(datasets=FakeDatasets(datasets=[] if dataset == "gone" else [pending]))
    context = run(world, load_context)["context"]

    assert (context.tier, context.dataset_slug, context.costs_available) == ("curated", None, False)
    assert context.search == SearchArea(lat=26.9167, lon=75.8167, radius_m=10_000)
    assert "dataset_missing" in caplog.messages


# --- research_places ---------------------------------------------------------------


def test_research_keeps_the_best_places_for_each_day() -> None:
    world = World(trip=trip_doc(days=1, end_date="2027-01-14"))
    candidates = through(world, load_context, research_places)["candidates"]

    assert world.places.calls == [(26.9124, 75.7873, 10_000)]
    assert (candidates.found_attractions, candidates.found_food) == (34, 30)
    assert (len(candidates.attractions), len(candidates.food)) == (20, 10)  # one day's pools
    assert {c.category for c in candidates.attractions} == {"attraction"}
    assert {c.category for c in candidates.food} == {"food"}
    assert "Hotel Pearl" not in {c.name for c in candidates.attractions + candidates.food}
    # History matches the trip; ties go to the nearer place, then the smaller id.
    assert [c.name for c in candidates.attractions[:4]] == [
        "Hawa Mahal",
        "Amber Fort",
        "Albert Hall Museum",
        "Central Park",
    ]
    distances = [c.distance_m for c in candidates.attractions[4:]]
    assert distances == sorted(distances)
    assert [c.name for c in candidates.food[:3]] == ["Food 0", "Food 1", "Food 2"]

    done = world.progress.of("research_places")[-1]
    assert done.message == "Found 30 candidate places"  # the kept pools: 20 + 10
    assert done.data == {
        "places": 30,
        "attractions": 34,
        "food": 30,
        "kept_attractions": 20,
        "kept_food": 10,
        "radius_m": 10_000,
    }


def test_longer_trips_keep_more() -> None:
    world = World()  # 3 days: room for 60 sights and 30 places to eat
    candidates = through(world, load_context, research_places)["candidates"]
    assert (len(candidates.attractions), len(candidates.food)) == (34, 30)


def test_a_candidate_carries_what_later_steps_need() -> None:
    world = World()
    candidates = through(world, load_context, research_places)["candidates"]
    by_name = {c.name: c for c in candidates.attractions + candidates.food}

    fort = by_name["Amber Fort"]
    assert fort.id == "osm:relation/2591473"
    assert fort.kind == "fort"
    assert fort.interest_tags == ["culture", "history", "photography"]
    assert fort.tags == {"opening_hours": "08:00-17:30"}  # names and the rest stay in the cache
    assert fort.distance_m == 0
    assert (
        fort.score == 0.375
    )  # 0.45 × ½ of the interests + 0.15 at the centre; no model, no Wikipedia (ADR 0072)
    assert fort.source.type == "osm"
    assert fort.visit_min.value == 150
    source = fort.visit_min.source
    assert (source.type, source.name, source.status) == (
        "curated",
        "Typical visit time",
        "estimated",
    )
    assert (source.reviewed_at, source.confidence) == (date(2026, 12, 16), "medium")

    assert by_name["Albert Hall Museum"].also_ids == ["osm:node/9"]
    assert by_name["Central Park"].tags == {"fee": "no"}
    assert by_name["Attraction 0"].visit_min.value == 60
    assert by_name["Food 0"].visit_min.value == 75
    assert by_name["Food 0"].interest_tags == ["food"]


def test_an_unlisted_kind_gets_the_default_visit_time() -> None:
    places = [place("osm:node/7", "Planetarium", "planetarium"), *enough_places()]
    world = World(places=FakePlaces(places_result(places)))
    candidates = through(world, load_context, research_places)["candidates"]
    planetarium = next(c for c in candidates.attractions if c.name == "Planetarium")
    assert (planetarium.visit_min.value, planetarium.interest_tags) == (60, [])


def test_a_datasets_own_durations_replace_the_defaults() -> None:
    own = Durations(refs=["numbeo"], minutes={"fort": 200}, default=90)
    world = World(datasets=FakeDatasets(datasets=[JAIPUR.model_copy(update={"durations": own})]))
    candidates = through(world, load_context, research_places)["candidates"]
    by_name = {c.name: c for c in candidates.attractions}

    assert by_name["Amber Fort"].visit_min.value == 200
    assert by_name["Attraction 0"].visit_min.value == 90
    assert by_name["Amber Fort"].visit_min.source.reviewed_at == JAIPUR.reviewed_at


def test_visit_times_reviewed_over_six_months_ago_have_low_confidence() -> None:
    world = World(now=datetime(2027, 7, 1, tzinfo=UTC))
    candidates = through(world, load_context, research_places)["candidates"]
    assert candidates.attractions[0].visit_min.source.confidence == "low"


def test_interests_outweigh_distance() -> None:
    near = place("osm:node/1", "Corner Shrine", "place_of_worship")  # culture: not wanted
    far = place("osm:node/2", "Old Fort", "fort", lat=26.9124 + 0.08)  # history, ~8.9 km out
    places = [near, far, *filler("attraction", 15), *filler("food", 15, start=5000)]
    world = World(places=FakePlaces(places_result(places)))
    candidates = through(world, load_context, research_places)["candidates"]
    names = [c.name for c in candidates.attractions]
    assert names.index("Old Fort") < names.index("Corner Shrine")


def test_places_unavailable_fails_the_job() -> None:
    down = Unavailable("overpass", "places_unavailable", "Overpass could not finish the search.")
    world = World(places=FakePlaces(down))
    state = run(world, load_context)
    failure = fails(world, research_places, state)

    assert (failure.code, failure.message) == ("places_unavailable", UNAVAILABLE)
    assert world.progress.of("research_places")[-1].data == {"code": "places_unavailable"}


@pytest.mark.parametrize(("attractions", "food"), [(14, 15), (15, 14)])
def test_too_few_places_fails_the_job(attractions: int, food: int) -> None:
    places = filler("attraction", attractions) + filler("food", food, start=5000)
    world = World(places=FakePlaces(places_result(places)))
    failure = fails(world, research_places, run(world, load_context))
    assert (failure.code, failure.message) == ("places_unavailable", TOO_FEW)


def test_missing_durations_are_an_operator_error(caplog: pytest.LogCaptureFixture) -> None:
    world = World(trip=trip_doc(destination=MAP_ONLY), datasets=FakeDatasets(defaults=None))
    state = run(world, load_context)
    with pytest.raises(RuntimeError):
        run(world, research_places, state)
    failed = world.progress.of("research_places")[-1]
    assert (failed.event, failed.message, failed.data) == (
        "failed",
        FAILED,
        {"code": "internal_error"},
    )
    assert "durations_missing" in caplog.messages


# --- fetch_weather -----------------------------------------------------------------


def test_weather_for_every_trip_day() -> None:
    world = World()
    state = through(world, load_context, fetch_weather)

    assert world.weather.calls == [
        {
            "lat": 26.9124,
            "lon": 75.7873,
            "tz": "Asia/Kolkata",
            "start": date(2027, 1, 14),
            "end": date(2027, 1, 16),
        }
    ]
    assert [d.date for d in state["weather"].days] == state["context"].dates
    done = world.progress.of("fetch_weather")[-1]
    assert done.message == "Forecast for 3 days"
    assert done.data == {"forecast": 3, "historical": 0, "unavailable": 0}


def test_unavailable_weather_does_not_stop_the_plan() -> None:
    world = World(weather=FakeWeather(all_unavailable(date(2027, 1, 14), 3)))
    state = through(world, load_context, fetch_weather)

    assert all(d.value is None for d in state["weather"].days)
    done = world.progress.of("fetch_weather")[-1]
    assert (done.event, done.message) == ("completed", "Weather unavailable")
    assert done.data == {"forecast": 0, "historical": 0, "unavailable": 3}


def test_weather_summary_names_each_kind() -> None:
    day = date(2027, 1, 14)
    typical = DayWeather(
        date=day,
        value=forecast(day, 1).days[0].value,
        source=climate_source("https://archive-api.open-meteo.com/v1/archive", NOW, 10),
    )
    mixed = WeatherResult(days=[forecast(day, 1).days[0], typical, no_weather(day, "x")])
    counts = Counter({"forecast": 1, "historical": 1, "unavailable": 1})
    assert summary(mixed, counts) == (
        "Forecast for 1 day, typical weather for 1 day, no weather for 1 day"
    )


# --- estimate_costs ----------------------------------------------------------------


def costed(world: World) -> PlanState:
    return through(world, load_context, research_places, estimate_costs)


def test_curated_prices_for_the_trips_tier() -> None:
    world = World()
    costs = costed(world)["costs"]

    assert costs.currency == "INR"
    source = costs.stay_per_room_night.source
    assert (source.type, source.name, source.status) == (
        "cost_index",
        "Jaipur cost index",
        "estimated",
    )
    assert (source.reviewed_at, source.confidence) == (date(2026, 12, 16), "medium")
    assert costs.stay_per_room_night.value == money(459_800, 459_800, 459_800)  # mid_range
    assert costs.room_occupancy == 2
    assert costs.meals["lunch"].value == money(35_000, 60_000, 110_000)
    assert costs.meals["dinner"].value == money(35_000, 60_000, 110_000)
    breakfast = costs.meals["breakfast"]
    assert breakfast.value is None
    assert (breakfast.source.reason, breakfast.source.name) == (
        "no_public_source",
        "Jaipur cost index",
    )
    assert costs.taxi.value == FareRule(
        base=money(5_000, 15_000, 20_000), base_km=Decimal(0), per_km=money(3_000, 5_000, 10_000)
    )
    assert costs.auto_rickshaw is None  # not in Jaipur's dataset
    assert costs.transit_ride is not None
    assert costs.transit_ride.value == money(600, 2_000, 4_000)
    assert costs.transit_day_pass is None
    # Same currency as the trip: nothing to convert, said so with a source.
    assert costs.fx is not None
    assert (costs.fx.base, costs.fx.quote, costs.fx.rate.value) == ("INR", "INR", Decimal(1))
    assert costs.fx.rate.source.name == "Same currency"


def test_budget_tier_prices() -> None:
    costs = costed(World(trip=trip_doc(stay_tier="budget")))["costs"]
    assert costs.stay_per_room_night.value == money(263_100, 263_100, 263_100)
    assert costs.meals["lunch"].value == money(15_000, 35_000, 70_000)


def test_an_entry_fee_for_every_sight() -> None:
    extra = [
        place("osm:way/455720627", "City Palace", "palace"),
        place("osm:way/999", "Jantar Mantar", "attraction", also_ids=["osm:way/102879535"]),
    ]
    world = World(places=FakePlaces(places_result(extra + enough_places())))
    state = costed(world)
    costs, attractions = state["costs"], state["candidates"].attractions
    fees = {f.place_id: f for f in costs.fees}

    assert [f.place_id for f in costs.fees] == [c.id for c in attractions]
    amber = fees["osm:relation/2591473"]
    assert (amber.domestic.value, amber.foreign.value) == (
        money(20_000, 20_000, 20_000),
        money(100_000, 100_000, 100_000),
    )
    assert amber.foreign.source.type == "cost_index"
    palace = fees["osm:way/455720627"]
    assert palace.domestic.value == money(40_000, 40_000, 40_000)
    assert (palace.foreign.value, palace.foreign.source.reason) == (None, "no_public_source")
    # A merged duplicate's id finds the fee too.
    assert fees["osm:way/999"].domestic.value == money(10_000, 10_000, 10_000)
    # OpenStreetMap's fee=no: free, and the source says who says so.
    park = fees["osm:way/1"]
    assert park.domestic.value == money(0, 0, 0)
    assert park.foreign.source.type == "osm"
    unknown = fees["osm:node/1000"]
    assert (unknown.domestic.value, unknown.domestic.source.reason) == (None, NO_FEE_DATA)


def test_map_only_trips_have_no_prices() -> None:
    world = World(trip=trip_doc(destination=MAP_ONLY))
    state = costed(world)
    costs = state["costs"]

    assert costs.currency is None
    missing: list[Fact[Any]] = [costs.stay_per_room_night, costs.taxi, *costs.meals.values()]
    missing += [f.domestic for f in costs.fees] + [f.foreign for f in costs.fees]
    assert all(f.value is None and f.source.reason == NO_COST_DATA for f in missing)
    assert len(costs.fees) == len(state["candidates"].attractions)
    assert (costs.fx, costs.auto_rickshaw, costs.transit_ride) == (None, None, None)
    assert world.rates.calls == []
    done = world.progress.of("estimate_costs")[-1]
    assert done.message == "No price data for this destination; costs will show as unavailable"


def test_costs_convert_to_the_trips_currency() -> None:
    world = World(trip=trip_doc(budget={"amount_minor": 50_000, "currency": "USD"}))
    costs = costed(world)["costs"]

    assert world.rates.calls == [("INR", "USD")]
    assert costs.currency == "INR"  # amounts stay local; the budget converts (§8.5)
    assert costs.fx is not None
    assert (costs.fx.rate.value, costs.fx.rate_date) == (Decimal("0.01198"), date(2026, 12, 21))
    done = world.progress.of("estimate_costs")[-1]
    # Priced: stay, lunch, dinner, taxi, a transit ride, and the fees of Amber Fort, Hawa
    # Mahal and Albert Hall (dataset) and Central Park (free). Unavailable: breakfast and
    # the other 30 sights' fees.
    assert done.message == "9 items priced, 31 unavailable"
    assert done.data is not None
    assert (done.data["priced"], done.data["unavailable"], done.data["fx"]) == (9, 31, "available")


def test_a_failed_exchange_rate_keeps_the_local_currency() -> None:
    world = World(
        trip=trip_doc(budget={"amount_minor": 50_000, "currency": "USD"}),
        rates=FakeRates(Unavailable("frankfurter", "fx_unavailable", "Frankfurter is down.")),
    )
    costs = costed(world)["costs"]

    assert costs.currency == "INR"
    assert costs.stay_per_room_night.value == money(459_800, 459_800, 459_800)
    assert costs.fx is not None
    assert costs.fx.rate == Fact[Decimal](value=None, source=costs.fx.rate.source)
    assert (costs.fx.rate.source.name, costs.fx.rate.source.reason) == (
        "Frankfurter",
        "fx_unavailable",
    )
    done = world.progress.of("estimate_costs")[-1]
    assert done.message.endswith("; conversion to USD unavailable")
    assert done.data is not None and done.data["fx"] == "unavailable"


@pytest.mark.parametrize(
    ("amount", "currency", "minor"),
    [("12.345", "USD", 1235), ("0.005", "EUR", 1), ("1500", "JPY", 1500), ("2631", "INR", 263100)],
)
def test_to_minor(amount: str, currency: str, minor: int) -> None:
    assert to_minor(Decimal(amount), currency) == minor


# --- progress on failure -----------------------------------------------------------


class BrokenPlaces(FakePlaces):
    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable:
        raise RuntimeError("connection reset")


def test_an_unexpected_error_is_reported_without_details() -> None:
    world = World(places=BrokenPlaces())
    state = run(world, load_context)
    with pytest.raises(RuntimeError):
        run(world, research_places, state)
    assert world.progress.kinds()[-2:] == [
        ("research_places", "started"),
        ("research_places", "failed"),
    ]
    failed = world.progress.events[-1]
    assert (failed.message, failed.data) == (FAILED, {"code": "internal_error"})


def test_a_cancelled_step_is_not_reported_as_failed() -> None:
    world = World()
    world.weather.hold = asyncio.Event()
    state = run(world, load_context)

    async def stop_part_way() -> None:
        task = asyncio.create_task(fetch_weather(state, world.runtime()))
        async with asyncio.timeout(10):
            await world.weather.called.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(stop_part_way())
    assert [e.event for e in world.progress.of("fetch_weather")] == ["started"]
