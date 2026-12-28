"""After an edit: the day's legs and the budget, worked out again in code (T-202, BUD-04).

No LLM and no network. The inputs are the edited version, the trip and its curated
dataset:

- **legs:** a stop whose previous stop changed gets a new leg, a straight-line
  estimate from the new previous stop (marked approximate). Its mode follows the trip's
  transport rule (§8.3). A day whose stops changed draws its line straight between
  them (dashed, MAP-06).
- **budget:** the §8.5 lines.
  - stay and food from the dataset;
  - transport from each day's legs and the dataset's fares;
  - activities from each attraction's stored entry fee.
  Then the 10% buffer, converted with the rate the version was made with. Meals stay in
  the food line, whatever stops are left.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

from app.core.db import Document
from app.core.provenance import Fact
from app.integrations.routing import Point, fallback_matrix, fallback_route, leg
from app.modules.destinations.dataset import Dataset
from app.modules.itinerary.schemas import Activity, Day, DayRoute, ItineraryVersion, Leg
from app.modules.trips.options import Currency, StayTier, Transport
from app.planning.budget import Amount, Estimate, Line, _line, _plus, _transport_day, assumed
from app.planning.nodes.costs import cost_estimates, no_cost_data, user_costs, web_costs
from app.planning.rules import BUFFER_PCT, leg_mode
from app.planning.state import Conversion, CostEstimates, PlanState
from app.planning.travel import Hop
from app.planning.version import _budget
from app.planning.web_prices import WEB_MEALS

EDITED = "edited_stop_order"  # why a leg or a day's line is a straight-line estimate


@dataclass(frozen=True)
class TripFacts:
    """What the budget needs from the trip (§11.1)."""

    travellers: int
    budget_minor: int
    currency: Currency
    stay_tier: StayTier
    transport: Transport
    cost_assumptions: dict[str, int | None] | None = None  # TRIP-09: Map-only

    @classmethod
    def of(cls, trip: Document) -> "TripFacts":
        return cls(
            travellers=trip["travellers"],
            budget_minor=trip["budget"]["amount_minor"],
            currency=trip["budget"]["currency"],
            stay_tier=trip["stay_tier"],
            transport=trip["transport"],
            cost_assumptions=trip.get("cost_assumptions"),
        )


def relink(day: Day, before: Day, transport: Transport) -> Day:
    """`day` with a new leg for every stop whose previous stop is not the one it had in
    `before`, and a straight line for the day if its stops changed."""
    previous_of = {
        s.id: (before.slots[i - 1].id if i else None) for i, s in enumerate(before.slots)
    }
    slots: list[Activity] = []
    for i, stop in enumerate(day.slots):
        prev = day.slots[i - 1] if i else None
        if prev is None:
            slots.append(stop.model_copy(update={"leg_from_previous": None}))
        elif previous_of.get(stop.id) == prev.id and stop.leg_from_previous is not None:
            slots.append(stop)
        else:
            a, b = (
                Point(lat=prev.place.lat, lon=prev.place.lon),
                Point(lat=stop.place.lat, lon=stop.place.lon),
            )
            matrix = fallback_matrix([a, b], EDITED)
            mode = leg_mode(transport, matrix.distance_m[0][1])
            hop = leg(matrix, 0, 1, mode)
            new = Leg(
                mode=hop.mode,
                km=Fact[float](value=hop.km.value, source=hop.km.source),
                min=Fact[int](value=math.ceil(hop.min.value), source=hop.min.source),
            )  # as the planner stores it (version.py)
            slots.append(stop.model_copy(update={"leg_from_previous": new}))
    same = [s.id for s in day.slots] == [s.id for s in before.slots]
    route = day.route if same else _straight(slots)
    return day.model_copy(update={"slots": slots, "route": route})


def _straight(slots: list[Activity]) -> DayRoute | None:
    if len(slots) < 2:
        return None
    line = fallback_route([Point(lat=s.place.lat, lon=s.place.lon) for s in slots], EDITED)
    return DayRoute(coordinates=line.coordinates, approximate=True, source=line.source)


class _Legs:
    """The day's stored legs as the budget's travel hops."""

    def __init__(self, day: Day) -> None:
        self._hops = [
            Hop(
                distance_m=(s.leg_from_previous.km.value or 0) * 1000,
                minutes=s.leg_from_previous.min.value or 0,
                mode="taxi" if s.leg_from_previous.mode == "drive" else s.leg_from_previous.mode,
                approximate=True,
                source=s.leg_from_previous.km.source,
            )
            for s in day.slots
            if s.leg_from_previous is not None
        ]

    def hops(self, _route: list[str]) -> list[Hop]:
        return self._hops


def _is_meal(stop: Activity, costs: CostEstimates) -> bool:
    """A meal stop carries one of the cost index's meal prices, value and source
    (version.py `_price`); a sight carries its entry fee. Any meal, not the one for its
    slot, so a lunch moved to the evening is still a meal."""
    # ADR 0078: a day kept from an earlier plan has that plan's web prices, not these.
    if stop.cost.source.name == WEB_MEALS:
        return True
    return any(stop.cost == meal for meal in costs.meals.values())


def recost(
    version: ItineraryVersion, trip: TripFacts, dataset: Dataset | None, now: datetime
) -> Any:
    """The version's budget for its days now, in the same shape as the planner's.
    Without a dataset, from the web prices it was made with (ADR 0078), else from the
    traveller's own estimates (TRIP-09), if any."""
    if dataset is None and version.web_rates is not None:
        return recost_with(
            version, trip, web_costs(version.web_rates, {}, [], fx=_conversion(version.fx))
        )
    if dataset is None:
        given = user_costs(trip.cost_assumptions, trip.currency)
        return recost_with(version, trip, no_cost_data([], given))
    fx = version.fx
    costs = cost_estimates(dataset, trip.stay_tier, [], fx=_conversion(fx), now=now)
    return recost_with(version, trip, costs)


def recost_with(version: ItineraryVersion, trip: TripFacts, costs: CostEstimates) -> Any:
    """The same, with the cost estimates already made (a regeneration's, T-205).
    None without curated prices (Map-only, §8.7)."""
    people, days = trip.travellers, len(version.days)
    if costs.currency is None:
        if costs.assumptions is None:
            return None
        sights = sum(1 for d in version.days for s in d.slots if not _is_meal(s, costs))
        state = {"context": _Context(trip), "costs": costs}
        return _budget(assumed(costs.assumptions, people, days, sights), cast(PlanState, state))
    rooms = -(-people // max(costs.room_occupancy, 1))
    stay = _line("stay", [(costs.stay_per_room_night, days * rooms)])
    food = _line("food", [(meal, people * days) for meal in costs.meals.values()])
    transport = Line("transport", Amount(), 0)
    activities = Line("activities", Amount(), 0)
    for day in version.days:
        route = [s.id for s in day.slots]
        transport = _plus(transport, _transport_day(route, costs, people, _Legs(day)))  # type: ignore[arg-type]
        for stop in day.slots:
            if _is_meal(stop, costs):
                continue
            if stop.cost.value is None:
                activities = _plus(activities, Line("activities", Amount(), 1))
            else:
                cost = Amount.of(stop.cost.value).times(people)
                activities = _plus(activities, Line("activities", cost, 0, 1, (stop.cost.source,)))
    known = [stay, food, transport, activities]
    subtotal = sum((line.amount for line in known), Amount())
    buffer = Line("buffer", subtotal.times(Decimal(BUFFER_PCT) / 100), 0, 1)
    base = stay.amount + food.amount
    found = Estimate(
        currency=costs.currency,
        lines=[*known, buffer],
        total=subtotal + buffer.amount,
        unknown=sum(line.unknown for line in known),
        minimum=base + base.times(Decimal(BUFFER_PCT) / 100),
    )
    state = {"context": _Context(trip), "costs": costs}
    return _budget(found, cast(PlanState, state))


@dataclass(frozen=True)
class _Context:
    """The part of the plan's context the budget reads."""

    trip: TripFacts

    @property
    def currency(self) -> Currency:
        return self.trip.currency

    @property
    def travellers(self) -> int:
        return self.trip.travellers

    @property
    def budget_minor(self) -> int:
        return self.trip.budget_minor


def _conversion(fx: Any) -> Conversion | None:
    if fx is None:
        return None
    rate: Fact[Decimal] = Fact(value=fx.rate, source=fx.source)
    rate_date: date | None = fx.rate_date
    return Conversion(base=fx.from_, quote=fx.to, rate=rate, rate_date=rate_date)
