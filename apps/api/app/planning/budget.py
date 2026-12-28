"""The trip's cost by §8.5's formulas (BUD-01, BUD-07; the critic's budget check, T-124).

All in the destination's currency, in minor units, as low / typical / high:

- Stay: nights × rooms × the stay tier's nightly rate. Nights = trip days, since
  every planned day ends with dinner in the city; rooms = ceil(travellers ÷ the
  dataset's room occupancy).
- Food: travellers × days × (breakfast + lunch + dinner) for the trip's meal tier.
- Local transport, per leg between stops: free when walked (up to 1.5 km, or a walking
  trip); a taxi fare per vehicle (ceil(travellers ÷ 4)), or, with only a price for a car
  hired by the day (ADR 0078), one hire per vehicle on a day with rides;
  a transit fare per traveller, capped per day at the day pass when there is one.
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

from app.core.provenance import Fact, SourceRef
from app.modules.itinerary.schemas import Money
from app.modules.trips.options import ZERO_DECIMAL, Currency
from app.planning.rules import BUFFER_PCT, TAXI_SEATS
from app.planning.state import (
    Candidate,
    CostEstimates,
    Draft,
    EntryFee,
    FareRule,
    PlanContext,
    UserCosts,
)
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
    priced: int = 0  # items with a price (a walked leg is priced: it is free)
    sources: tuple[SourceRef, ...] = ()  # what the known part was calculated from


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
    """None without curated prices (Map-only, §8.7), unless the traveller gave their
    own estimates (TRIP-09): then those, added up by `assumed`."""
    people, days = context.travellers, len(context.dates)
    if costs.currency is None:
        if costs.assumptions is None:
            return None
        sights = sum(
            1
            for s in (s for d in draft.days for s in d.slots)
            if (p := places.get(s.place_id)) is not None and p.category == "attraction"
        )
        return assumed(costs.assumptions, people, days, sights)

    rooms = math.ceil(people / max(costs.room_occupancy, 1))
    stay = _line("stay", [(costs.stay_per_room_night, days * rooms)])
    food = _line("food", [(meal, people * days) for meal in costs.meals.values()])

    transport = Line("transport", Amount(), 0)
    for day in draft.days:
        route = [s.place_id for s in day.slots]
        transport = _plus(transport, _transport_day(route, costs, people, travel))

    fees = {f.place_id: f for f in costs.fees}
    activities = Line("activities", Amount(), 0)
    for stop in (s for d in draft.days for s in d.slots):
        place = places.get(stop.place_id)
        if place is None or place.category != "attraction":
            continue  # meals are in the food line
        fee = fee_fact(fees.get(stop.place_id))
        if fee is None or fee.value is None:
            activities = _plus(activities, Line("activities", Amount(), 1))
        else:
            cost = Amount.of(fee.value).times(people)
            activities = _plus(activities, Line("activities", cost, 0, 1, (fee.source,)))

    known = [stay, food, transport, activities]
    subtotal = sum((line.amount for line in known), Amount())
    buffer = Line("buffer", subtotal.times(Decimal(BUFFER_PCT) / 100), 0, 1)
    base = stay.amount + food.amount
    return Estimate(
        currency=costs.currency,
        lines=[*known, buffer],
        total=subtotal + buffer.amount,
        unknown=sum(line.unknown for line in known),
        minimum=base + base.times(Decimal(BUFFER_PCT) / 100),
    )


def assumed(given: UserCosts, people: int, days: int, sights: int) -> Estimate:
    """TRIP-09 (T-214): a Map-only trip's budget from the traveller's own figures, in
    the trip's currency. Stay = days × per night (the whole group; nights = days, as
    above); food = travellers × days × per person per day; transport = days × per day
    (the whole group). Entry fees stay unknown, one per sight; a figure left out leaves
    its line unknown (one item). Buffer: 10% of what is known."""

    def line(category: Category, price: Fact[Money] | None, count: int) -> Line:
        if price is None or price.value is None:
            return Line(category, Amount(), 1)
        return Line(category, Amount.of(price.value).times(count), 0, 1, (price.source,))

    stay = line("stay", given.stay_per_night, days)
    food = line("food", given.food_per_person_day, people * days)
    transport = line("transport", given.transport_per_day, days)
    activities = Line("activities", Amount(), sights)
    known = [stay, food, transport, activities]
    subtotal = sum((x.amount for x in known), Amount())
    buffer = Line("buffer", subtotal.times(Decimal(BUFFER_PCT) / 100), 0, 1)
    base = stay.amount + food.amount
    return Estimate(
        currency=given.currency,
        lines=[*known, buffer],
        total=subtotal + buffer.amount,
        unknown=sum(x.unknown for x in known),
        minimum=base + base.times(Decimal(BUFFER_PCT) / 100),
    )


def entry_fee(fee: EntryFee | None) -> Amount | None:
    """A sight's fee per person: the higher of the known domestic and foreign fees."""
    fact = fee_fact(fee)
    return Amount.of(fact.value) if fact is not None and fact.value is not None else None


def fee_fact(fee: EntryFee | None) -> Fact[Money] | None:
    """The fee `entry_fee` uses, with its source: the higher known one, else the
    domestic fee's unavailable source. None when the sight has no fee entry."""
    if fee is None:
        return None
    known = [f for f in (fee.domestic, fee.foreign) if f.value is not None]
    if not known:
        return fee.domestic
    return max(known, key=lambda f: f.value.typical_minor if f.value else 0)


def convert(minor: int, base: Currency, quote: Currency, rate: Decimal) -> int:
    """Minor units of `base` to minor units of `quote` at `rate` (quote per base)."""
    major = Decimal(minor) / _scale(base)
    return _round(major * rate * _scale(quote))


def converted(amount: Amount, base: Currency, quote: Currency, rate: Decimal) -> Amount:
    return Amount(*(convert(v, base, quote, rate) for v in amount.parts()))


def total_in(found: Estimate, quote: Currency, rate: Decimal) -> Amount:
    """The total in `quote`: each line converted, then added. Converting the total
    instead can round a unit away from its lines; the saved budget, the Budget view
    and the critic all use this sum, so they agree to the minor unit (T-129)."""
    if found.currency == quote:
        return found.total
    return sum(
        (converted(line.amount, found.currency, quote, rate) for line in found.lines), Amount()
    )


def format_money(minor: int, currency: Currency) -> str:
    """'INR 41,250': whole units, for messages."""
    return f"{currency} {round(Decimal(minor) / _scale(currency)):,}"


def _transport_day(route: list[str], costs: CostEstimates, people: int, travel: Travel) -> Line:
    taxis = math.ceil(people / TAXI_SEATS)
    fare, unknown, priced, transit_rides = Amount(), 0, 0, 0
    car_day = costs.car_day.value if costs.car_day else None
    hired = False
    sources: list[SourceRef] = []
    for hop in travel.hops(route):
        if hop.mode == "walk":
            priced += 1  # free (§8.5)
            continue
        if hop.source is not None:
            sources.append(hop.source)  # the road distance it is priced on
        if hop.mode == "transit":
            transit_rides += 1
            continue
        if costs.taxi.value is None and car_day is not None:
            hired = True  # ADR 0078: one hire covers the day's rides
            priced += 1
        elif costs.taxi.value is None:
            unknown += 1
        else:
            fare += _taxi(costs.taxi.value, hop.distance_m).times(taxis)
            priced += 1
            sources.append(costs.taxi.source)
    if hired and car_day is not None and costs.car_day is not None:
        fare += Amount.of(car_day).times(taxis)
        sources.append(costs.car_day.source)
    if transit_rides:
        ride = costs.transit_ride
        if ride is None or ride.value is None:
            unknown += transit_rides
        else:
            per_person = Amount.of(ride.value).times(transit_rides)
            sources.append(ride.source)
            day_pass = costs.transit_day_pass.value if costs.transit_day_pass else None
            if day_pass is not None:
                cap = Amount.of(day_pass)
                per_person = Amount(
                    *(min(a, b) for a, b in zip(per_person.parts(), cap.parts(), strict=True))
                )
            fare += per_person.times(people)
            priced += transit_rides
    return Line("transport", fare, unknown, priced, tuple(sources))


def _taxi(rule: FareRule, distance_m: float) -> Amount:
    extra_km = max(Decimal(str(round(distance_m / 1000, 3))) - rule.base_km, Decimal(0))
    return Amount.of(rule.base) + Amount.of(rule.per_km).times(extra_km)


def _line(category: Category, items: list[tuple[Fact[Money], int]]) -> Line:
    line = Line(category, Amount(), 0)
    for price, count in items:
        if price.value is None:
            line = _plus(line, Line(category, Amount(), 1))
        else:
            amount = Amount.of(price.value).times(count)
            line = _plus(line, Line(category, amount, 0, 1, (price.source,)))
    return line


def _plus(line: Line, more: Line) -> Line:
    """Two parts of one line: amounts and counts added, each source kept once."""
    sources = list(line.sources)
    sources += [s for s in more.sources if s not in sources]
    return Line(
        line.category,
        line.amount + more.amount,
        line.unknown + more.unknown,
        line.priced + more.priced,
        tuple(sources),
    )


def _scale(currency: str) -> Decimal:
    return Decimal(1) if currency in ZERO_DECIMAL else Decimal(100)


def _round(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))
