"""The trip's cost by §8.5's formulas (BUD-01, BUD-07; the critic's budget check, T-124).

All in the destination's currency, in minor units, as low / typical / high:

- Stay: nights × rooms × the stay tier's nightly rate. Nights = trip days, since
  every planned day ends with dinner in the city; rooms = ceil(travellers ÷ the
  dataset's room occupancy).
- Food: travellers × days × (breakfast + lunch + dinner) for the trip's meal tier.
- Local transport, per leg between stops: free when walked (up to 1.5 km, or a walking
  trip); a taxi fare per vehicle (ceil(travellers ÷ 4)); a transit fare per traveller,
  capped per day at the day pass when there is one.
- Activities: each sight's entry fee × travellers. Where domestic and foreign fees
  differ, the higher is used, since the trip doesn't say which applies (ADR 0013).
- Buffer: 10% of the known subtotal.

A price that is unavailable is counted in `unknown`, never guessed (§8.5). Nothing
here calls a service: legs come from the clusters' road tables (app/planning/travel.py).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.core.provenance import Fact
from app.modules.itinerary.schemas import Money
from app.modules.trips.options import ZERO_DECIMAL, Currency
from app.planning.rules import BUFFER_PCT, TAXI_SEATS
from app.planning.state import Candidate, CostEstimates, Draft, EntryFee, FareRule, PlanContext
from app.planning.travel import Travel

Category = Literal["stay", "food", "transport", "activities", "buffer"]


@dataclass(frozen=True)
class Amount:
    """Minor units of one currency."""

    low: int = 0
    typical: int = 0
    high: int = 0

    def __add__(self, other: "Amount") -> "Amount":
        return Amount(self.low + other.low, self.typical + other.typical, self.high + other.high)

    def times(self, factor: int | Decimal) -> "Amount":
        return Amount(*(_round(Decimal(v) * Decimal(factor)) for v in self.parts()))

    def parts(self) -> tuple[int, int, int]:
        return self.low, self.typical, self.high

    @staticmethod
    def of(money: Money) -> "Amount":
        return Amount(money.low_minor, money.typical_minor, money.high_minor)


@dataclass(frozen=True)
class Line:
    category: Category
    amount: Amount
    unknown: int  # items in this line with no price


@dataclass(frozen=True)
class Estimate:
    currency: Currency  # the destination's
    lines: list[Line]
    total: Amount
    unknown: int
    # Stay, food and their buffer: what this stay tier costs whatever the plan.
    minimum: Amount


def estimate(
    draft: Draft,
    context: PlanContext,
    costs: CostEstimates,
    places: Mapping[str, Candidate],
    travel: Travel,
) -> Estimate | None:
    """None without curated prices (Map-only, §8.7)."""
    if costs.currency is None:
        return None
    people, days = context.travellers, len(context.dates)

    rooms = math.ceil(people / max(costs.room_occupancy, 1))
    stay = _line("stay", [(costs.stay_per_room_night, days * rooms)])
    food = _line("food", [(meal, people * days) for meal in costs.meals.values()])

    transport, transport_unknown = Amount(), 0
    for day in draft.days:
        route = [s.place_id for s in day.slots]
        fare, missing = _transport_day(route, costs, people, travel)
        transport, transport_unknown = transport + fare, transport_unknown + missing

    fees = {f.place_id: f for f in costs.fees}
    activities, activities_unknown = Amount(), 0
    for stop in (s for d in draft.days for s in d.slots):
        place = places.get(stop.place_id)
        if place is None or place.category != "attraction":
            continue  # meals are in the food line
        fee = entry_fee(fees.get(stop.place_id))
        if fee is None:
            activities_unknown += 1
        else:
            activities += fee.times(people)

    known = [
        stay,
        food,
        Line("transport", transport, transport_unknown),
        Line("activities", activities, activities_unknown),
    ]
    subtotal = sum((line.amount for line in known), Amount())
    buffer = Line("buffer", subtotal.times(Decimal(BUFFER_PCT) / 100), 0)
    base = stay.amount + food.amount
    return Estimate(
        currency=costs.currency,
        lines=[*known, buffer],
        total=subtotal + buffer.amount,
        unknown=sum(line.unknown for line in known),
        minimum=base + base.times(Decimal(BUFFER_PCT) / 100),
    )


def entry_fee(fee: EntryFee | None) -> Amount | None:
    """A sight's fee per person: the higher of the known domestic and foreign fees."""
    if fee is None:
        return None
    known = [m.value for m in (fee.domestic, fee.foreign) if m.value is not None]
    return Amount.of(max(known, key=lambda m: m.typical_minor)) if known else None


def convert(minor: int, base: Currency, quote: Currency, rate: Decimal) -> int:
    """Minor units of `base` to minor units of `quote` at `rate` (quote per base)."""
    major = Decimal(minor) / _scale(base)
    return _round(major * rate * _scale(quote))


def format_money(minor: int, currency: Currency) -> str:
    """'INR 41,250': whole units, for messages."""
    return f"{currency} {round(Decimal(minor) / _scale(currency)):,}"


def _transport_day(
    route: list[str], costs: CostEstimates, people: int, travel: Travel
) -> tuple[Amount, int]:
    taxis = math.ceil(people / TAXI_SEATS)
    fare, unknown, transit_rides = Amount(), 0, 0
    for hop in travel.hops(route):
        if hop.mode == "walk":
            continue
        if hop.mode == "transit":
            transit_rides += 1
            continue
        if costs.taxi.value is None:
            unknown += 1
        else:
            fare += _taxi(costs.taxi.value, hop.distance_m).times(taxis)
    if transit_rides:
        ride = costs.transit_ride.value if costs.transit_ride else None
        if ride is None:
            unknown += transit_rides
        else:
            per_person = Amount.of(ride).times(transit_rides)
            day_pass = costs.transit_day_pass.value if costs.transit_day_pass else None
            if day_pass is not None:
                cap = Amount.of(day_pass)
                per_person = Amount(
                    *(min(a, b) for a, b in zip(per_person.parts(), cap.parts(), strict=True))
                )
            fare += per_person.times(people)
    return fare, unknown


def _taxi(rule: FareRule, distance_m: float) -> Amount:
    extra_km = max(Decimal(str(round(distance_m / 1000, 3))) - rule.base_km, Decimal(0))
    return Amount.of(rule.base) + Amount.of(rule.per_km).times(extra_km)


def _line(category: Category, items: list[tuple[Fact[Money], int]]) -> Line:
    amount, unknown = Amount(), 0
    for price, count in items:
        if price.value is None:
            unknown += 1
        else:
            amount += Amount.of(price.value).times(count)
    return Line(category, amount, unknown)


def _scale(currency: str) -> Decimal:
    return Decimal(1) if currency in ZERO_DECIMAL else Decimal(100)


def _round(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))
