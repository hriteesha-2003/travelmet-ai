"""The budget's §8.5 formulas, in minor units (T-124, BUD-01, BUD-07).

The prices start from the Jaipur fixture (tests/unit/planning_fakes.py) and are set
here to round numbers, so each formula reads in the test. Legs come from `Legs`, a
`Travel` whose every hop has one mode and distance.
"""

import asyncio
from collections.abc import Mapping
from decimal import Decimal

import pytest

from app.core.provenance import Fact, SourceRef, unavailable
from app.integrations.routing import LegMode
from app.modules.itinerary.schemas import Money
from app.planning.budget import (
    Amount,
    Estimate,
    Line,
    convert,
    entry_fee,
    estimate,
    format_money,
    total_in,
)
from app.planning.nodes.context import load_context
from app.planning.nodes.costs import estimate_costs
from app.planning.nodes.research import research_places
from app.planning.nodes.weather import fetch_weather
from app.planning.state import (
    Candidate,
    CostEstimates,
    Draft,
    EntryFee,
    FareRule,
    PlanContext,
    PlannedDay,
    PlannedStop,
    PlanState,
)
from app.planning.travel import Hop, Travel
from tests.unit.planning_fakes import World

HAWA, AMBER, PARK = "osm:node/542886858", "osm:relation/2591473", "osm:way/1"
FOOD0 = "osm:node/5000"
INDEX = SourceRef(type="cost_index", name="Jaipur cost index", status="estimated")


Fixture = tuple[PlanContext, CostEstimates, Mapping[str, Candidate]]


def money(typical: int, low: int | None = None, high: int | None = None) -> Money:
    low, high = typical if low is None else low, typical if high is None else high
    return Money(low_minor=low, typical_minor=typical, high_minor=high, currency="INR")


def inr(typical: int, low: int | None = None, high: int | None = None) -> Fact[Money]:
    return Fact[Money](value=money(typical, low, high), source=INDEX)


NONE: Fact[Money] = Fact[Money](value=None, source=unavailable("Price", "no_public_source"))


class Legs(Travel):
    def __init__(self, mode: LegMode, distance_m: float) -> None:
        self.mode, self.distance_m = mode, distance_m
        self._cache = {}

    def _measure(self, a: str, b: str) -> Hop:
        return Hop(self.distance_m, 10.0, self.mode, approximate=False)


@pytest.fixture(scope="module")
def fixture() -> Fixture:
    world, state = World(), PlanState()
    for node in (load_context, research_places, fetch_weather, estimate_costs):
        state.update(asyncio.run(node(state, world.runtime())))
    candidates = state["candidates"]
    places = {c.id: c for c in [*candidates.attractions, *candidates.food]}
    base = state["costs"].model_copy(
        update={
            "stay_per_room_night": inr(400_000, 300_000, 600_000),
            "room_occupancy": 2,
            "meals": {"breakfast": NONE, "lunch": inr(50_000), "dinner": inr(80_000)},
            "fees": [],
        }
    )
    return state["context"], base, places


def draft(*days: list[str]) -> Draft:
    planned = [
        PlannedDay(
            day=n,
            title=f"Day {n}",
            slots=[
                PlannedStop(
                    slot="morning", place_id=p, start="09:00", why_tag="history", why="Fits"
                )
                for p in stops
            ],
            attempt=1,
        )
        for n, stops in enumerate(days, start=1)
    ]
    return Draft(days=planned, attempt=1, repaired=False, provider="fake", model="fake")


def run(
    fixture: Fixture,
    plan: Draft,
    travel: Travel | None = None,
    travellers: int = 2,
    **costs: object,
) -> Estimate:
    context, base, places = fixture
    result = estimate(
        plan,
        context.model_copy(update={"travellers": travellers}),
        base.model_copy(update=costs),
        places,
        travel or Legs("walk", 500),
    )
    assert result is not None
    return result


def line(result: Estimate, category: str) -> tuple[Amount, int]:
    (found,) = [x for x in result.lines if x.category == category]
    return found.amount, found.unknown


def test_stay_is_nights_by_rooms_by_the_nightly_rate(fixture: Fixture) -> None:
    result = run(fixture, draft([], [], []), travellers=3)

    # 3 nights (one per trip day) × ceil(3 ÷ 2) = 2 rooms.
    assert line(result, "stay") == (Amount(1_800_000, 2_400_000, 3_600_000), 0)


def test_food_is_each_meal_per_traveller_per_day_and_a_missing_price_is_counted(
    fixture: Fixture,
) -> None:
    result = run(fixture, draft([], [], []))

    # 2 travellers × 3 days × (lunch 500 + dinner 800); breakfast has no price.
    assert line(result, "food") == (Amount(780_000, 780_000, 780_000), 1)


def test_walked_legs_are_free(fixture: Fixture) -> None:
    result = run(fixture, draft([HAWA, FOOD0, AMBER]), Legs("walk", 1200))

    assert line(result, "transport") == (Amount(), 0)


def test_a_taxi_is_priced_per_vehicle_by_distance(fixture: Fixture) -> None:
    rule = FareRule(base=money(10_000), base_km=Decimal(2), per_km=money(2_000))
    taxi = Fact[FareRule](value=rule, source=INDEX)
    result = run(fixture, draft([HAWA, FOOD0, AMBER]), Legs("taxi", 5000), travellers=5, taxi=taxi)

    # Per leg: 100 + 3 km × 20 = 160, for ceil(5 ÷ 4) = 2 taxis; 2 legs.
    assert line(result, "transport") == (Amount(64_000, 64_000, 64_000), 0)


def test_a_taxi_with_no_fare_is_counted_unknown(fixture: Fixture) -> None:
    taxi = Fact[FareRule](value=None, source=unavailable("Taxi fare", "no_public_source"))
    result = run(fixture, draft([HAWA, FOOD0, AMBER]), Legs("taxi", 5000), taxi=taxi)

    assert line(result, "transport") == (Amount(), 2)


def test_transit_is_per_traveller_capped_by_the_day_pass(fixture: Fixture) -> None:
    four_rides = draft([HAWA, FOOD0, AMBER, PARK, HAWA])
    bus = Legs("transit", 4000)
    capped = run(fixture, four_rides, bus, transit_ride=inr(3_000), transit_day_pass=inr(10_000))
    uncapped = run(fixture, four_rides, bus, transit_ride=inr(3_000), transit_day_pass=None)

    # 4 rides × 30 = 120 a head, or the 100 pass; 2 travellers.
    assert line(capped, "transport") == (Amount(20_000, 20_000, 20_000), 0)
    assert line(uncapped, "transport") == (Amount(24_000, 24_000, 24_000), 0)


def test_activities_use_the_higher_fee_and_count_a_missing_one(fixture: Fixture) -> None:
    fees = [
        EntryFee(place_id=HAWA, domestic=inr(5_000), foreign=inr(20_000)),
        EntryFee(place_id=AMBER, domestic=inr(10_000), foreign=NONE),
    ]
    result = run(fixture, draft([HAWA, FOOD0, AMBER, PARK]), fees=fees)

    # (200 + 100) × 2 travellers; Central Park has no fee entry; the meal isn't an activity.
    assert line(result, "activities") == (Amount(60_000, 60_000, 60_000), 1)
    assert result.unknown == 2  # Central Park, and breakfast


def test_the_buffer_and_the_tiers_minimum(fixture: Fixture) -> None:
    fees = [EntryFee(place_id=HAWA, domestic=inr(10_000), foreign=NONE)]
    result = run(fixture, draft([HAWA], [], []), fees=fees)

    stay, food, activities = 1_200_000, 780_000, 20_000  # typical; 2 travellers, 1 room
    assert line(result, "buffer")[0].typical == (stay + food + activities) // 10
    assert result.total.typical == (stay + food + activities) * 11 // 10
    assert result.minimum.typical == (stay + food) * 11 // 10


def test_no_curated_prices_means_no_estimate(fixture: Fixture) -> None:
    context, base, places = fixture
    no_prices = base.model_copy(update={"currency": None})

    assert estimate(draft([]), context, no_prices, places, Legs("walk", 1)) is None


def test_entry_fee() -> None:
    assert entry_fee(None) is None
    assert entry_fee(EntryFee(place_id=HAWA, domestic=NONE, foreign=NONE)) is None
    assert entry_fee(EntryFee(place_id=HAWA, domestic=inr(1), foreign=NONE)) == Amount(1, 1, 1)


def test_convert_and_format() -> None:
    assert convert(100_000, "INR", "USD", Decimal("0.012")) == 1_200  # INR 1,000 → USD 12.00
    assert convert(1_000, "USD", "JPY", Decimal("150")) == 1_500  # USD 10.00 → JPY 1,500
    assert convert(1_500, "JPY", "USD", Decimal("0.0067")) == 1_005
    assert format_money(4_125_000, "INR") == "INR 41,250"
    assert format_money(1_500, "JPY") == "JPY 1,500"


def test_a_converted_total_is_the_sum_of_its_converted_lines() -> None:
    """T-129: the Budget view's lines add up to its total, in any currency."""
    rate = Decimal("0.01198")
    half = Amount(125, 125, 125)  # INR 1.25 → USD 0.014975: one cent each
    found = Estimate(
        currency="INR",
        lines=[Line("stay", half, 0, 1), Line("food", half, 0, 1)],
        total=half + half,
        unknown=0,
        minimum=Amount(),
    )
    assert convert(250, "INR", "USD", rate) == 3  # the total converted at once rounds up
    assert total_in(found, "USD", rate) == Amount(2, 2, 2)
    assert total_in(found, "INR", Decimal(1)) == found.total
