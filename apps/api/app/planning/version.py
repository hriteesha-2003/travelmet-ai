"""The itinerary version the graph saves (§11.4, T-125, BUD-01–03, BUD-07, ITIN-10).

Pure: built from the plan's state and the days' route lines, with no I/O, so a retry
builds the same document. The Planner chose the places, times, titles and why lines;
everything else comes from sourced data (§10.3):

- each stop: the place's name and position (OpenStreetMap), visit minutes (curated or
  derived), its price per person (an entry fee, or the meal's price from the cost
  index), the leg from the previous stop (app/planning/travel.py), and links;
- each day: its weather, its route line, and practical notes (app/planning/notes.py);
- the budget (§8.5, app/planning/budget.py) in the trip's currency, or the local one
  when there is no rate (§17);
- the critic's findings as issues, and `needs_review` while any is critical (§10.4).

A trip day the draft lacks (a revision that failed, §10.5) is kept as an empty day,
so the version always covers the trip; the critic's finding says why it is empty.
"""

import math
from collections.abc import Mapping
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.core.provenance import Fact, Prose, SourceRef, unavailable
from app.integrations.places import osm_url
from app.integrations.routing import Route
from app.integrations.weather import DayWeather
from app.modules.itinerary.schemas import (
    Activity,
    Alternative,
    BudgetCategory,
    BudgetLine,
    Day,
    DayRoute,
    Fx,
    Generation,
    Issue,
    ItineraryBudget,
    ItineraryVersion,
    Leg,
    Link,
    Money,
    Place,
    Slot,
    VersionStatus,
    Weather,
    Why,
)
from app.modules.trips.options import Interest
from app.planning.budget import Amount, Estimate, converted, estimate, fee_fact, total_in
from app.planning.critic import MEAL_WHY, NEARBY_WHY
from app.planning.notes import day_notes
from app.planning.rules import MAX_LINKS
from app.planning.state import Candidate, Meal, PlannedDay, PlannedStop, PlanState
from app.planning.travel import Travel

CALCULATED = "Calculated by Travelmet"
TEMPLATE = "Travelmet template"
NO_PRICE = "no_price_data"
FORMULAS: dict[BudgetCategory, str] = {  # §8.5, shown with each line's source (BUD-03)
    "stay": "Calculated: nights × rooms × the stay tier's nightly rate",
    "food": "Calculated: travellers × days × each meal",
    "transport": "Calculated: each leg's fare by road distance; walking is free",
    "activities": "Calculated: entry fee × travellers",
    "buffer": "Calculated: 10% of the known subtotal",
}
MEAL_OF_SLOT: dict[Slot, Meal] = {"morning": "breakfast", "afternoon": "lunch", "evening": "dinner"}


def build_version(
    state: PlanState,
    *,
    job_id: str,
    user_id: str,
    number: int,
    routes: Mapping[int, Route],
    now: datetime,
) -> ItineraryVersion:
    context, draft, critique = state["context"], state["draft"], state["issues"]
    candidates, clusters = state["candidates"], state["clusters"]
    places = {c.id: c for c in [*candidates.attractions, *candidates.food]}
    travel = Travel(clusters, places, context.transport)
    weather = {w.date: w for w in state["weather"].days}
    planned = {d.day: d for d in draft.days}
    model = SourceRef(
        type="llm_generated", name=f"Planner ({draft.provider} {draft.model})", status="estimated"
    )

    days = []
    for number_of_day, on in enumerate(context.dates, start=1):
        day = planned.get(number_of_day)
        days.append(
            _day(
                number_of_day,
                day,
                on_weather=weather.get(on),
                state=state,
                places=places,
                travel=travel,
                route=routes.get(number_of_day),
                model=model,
            )
            if day is not None
            else _empty_day(number_of_day, weather.get(on), state)
        )

    issues = [
        Issue(check=f.check, severity=f.severity, day=f.day, message=f.message)
        for f in critique.findings
    ]
    status: VersionStatus = (
        "needs_review" if any(i.severity == "critical" for i in issues) else "proposed"
    )
    found = estimate(draft, context, state["costs"], places, travel)
    return ItineraryVersion(
        trip_id=context.trip_id,
        user_id=user_id,
        version=number,
        status=status,
        created_from="generation",
        created_at=now,
        fx=_fx(state),
        days=days,
        budget=_budget(found, state),
        web_rates=state["costs"].web_rates,
        issues=issues,
        generation=Generation(
            job_id=job_id,
            provider=draft.provider,
            model=draft.model,
            attempts=state["attempts"].made,
        ),
    )


# --- Days and stops -------------------------------------------------------------------


def alternatives(state: PlanState) -> list[Alternative]:
    """Every candidate as a ready replacement (T-204, ITIN-05): name, visit length, fee
    and links from the same sources as a stop, and the §10.4 template reason. Which are
    unused is decided when they are asked for, against the version then."""
    interests = state["context"].interests
    costs = state["costs"]
    fees = {f.place_id: f for f in costs.fees}
    found = state["candidates"]
    result = []
    for place in [*found.attractions, *found.food]:
        if place.category == "food":
            tag: Interest = "food" if "food" in interests else interests[0]
            text = f"Fits your interest in {tag}" if tag == "food" else MEAL_WHY
            fee = None
        else:
            served = [t for t in place.interest_tags if t in interests]
            tag = served[0] if served else interests[0]
            text = f"Fits your interest in {tag}" if served else NEARBY_WHY
            fee = fee_fact(fees.get(place.id)) or Fact[Money](
                value=None, source=unavailable("Entry fee", "no_fee_data")
            )
        result.append(
            Alternative(
                place=Place(
                    id=place.id,
                    name=Fact[str](value=place.name, source=place.source),
                    lat=place.lat,
                    lon=place.lon,
                    kind=place.kind,
                ),
                category=place.category,
                duration_min=place.visit_min,
                fee=fee,
                why=Why(value=text, tag=tag, source=_template()),
                links=_links(place),
            )
        )
    return result


def _day(
    number: int,
    day: PlannedDay,
    *,
    on_weather: DayWeather | None,
    state: PlanState,
    places: Mapping[str, Candidate],
    travel: Travel,
    route: Route | None,
    model: SourceRef,
) -> Day:
    slots, legs = [], []
    previous: str | None = None
    for n, stop in enumerate(day.slots, start=1):
        place = places[stop.place_id]  # the critic rejected any id that is no candidate
        leg = None
        if previous is not None:
            sourced = travel.leg(previous, stop.place_id)
            legs.append(sourced)
            leg = Leg(
                mode=sourced.mode,
                km=Fact[float](value=sourced.km.value, source=sourced.km.source),
                min=Fact[int](value=math.ceil(sourced.min.value), source=sourced.min.source),
            )
        slots.append(
            Activity(
                id=f"act_d{number}s{n}",
                slot=stop.slot,
                start=stop.start,
                place=Place(
                    id=place.id,
                    name=Fact[str](value=place.name, source=place.source),
                    lat=place.lat,
                    lon=place.lon,
                    kind=place.kind,
                ),
                duration_min=place.visit_min,
                cost=_price(stop, place, state),
                why=Why(
                    value=stop.why,
                    tag=stop.why_tag,
                    source=model if stop.why_from == "model" else _template(),
                ),
                leg_from_previous=leg,
                links=_links(place),
            )
        )
        previous = stop.place_id
    route_ids = [s.place_id for s in day.slots]
    approximate = any(h.approximate for h in travel.hops(route_ids))
    return Day(
        day=number,
        date=state["context"].dates[number - 1],
        title=Prose(value=day.title, source=model),
        weather=_weather(on_weather),
        notes=list(day_notes([s.start for s in day.slots], legs, approximate, on_weather)),
        slots=slots,
        route=_route(route),
    )


def _empty_day(number: int, on_weather: DayWeather | None, state: PlanState) -> Day:
    return Day(
        day=number,
        date=state["context"].dates[number - 1],
        title=Prose(value=f"Day {number}", source=_template()),
        weather=_weather(on_weather),
        slots=[],
    )


def _price(stop: PlannedStop, place: Candidate, state: PlanState) -> Fact[Money]:
    """Per person: the entry fee `budget.py` counts, or the meal's price for its slot."""
    costs = state["costs"]
    if place.category == "attraction":
        fee = fee_fact(next((f for f in costs.fees if f.place_id == place.id), None))
        return fee or Fact[Money](value=None, source=unavailable("Entry fee", "no_fee_data"))
    return costs.meals[MEAL_OF_SLOT[stop.slot]]


def _weather(day: DayWeather | None) -> Fact[Weather]:
    if day is None:
        return Fact[Weather](value=None, source=unavailable("Weather", "no_data"))
    w = day.value
    if w is None:
        return Fact[Weather](value=None, source=day.source)
    if w.t_max_c is None:  # nothing to show as the day's weather
        return Fact[Weather](value=None, source=unavailable(day.source.name, "no_data"))
    return Fact[Weather](
        value=Weather(t_max_c=w.t_max_c, t_min_c=w.t_min_c, rain_prob=w.rain_prob),
        source=day.source,
    )


def _route(route: Route | None) -> DayRoute | None:
    if route is None or len(route.coordinates) < 2:
        return None
    return DayRoute(
        coordinates=route.coordinates, approximate=route.approximate, source=route.source
    )


def _links(place: Candidate) -> list[Link]:
    links = [Link(label="OpenStreetMap", url=place.source.url or osm_url(place.id))]
    website = place.tags.get("website", "")
    if website.startswith(("https://", "http://")) and len(website) <= 500:
        links.append(Link(label="Website", url=website))
    lang, _, title = place.tags.get("wikipedia", "").partition(":")
    if lang.isalpha() and len(lang) <= 3 and title:
        url = f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"
        if len(url) <= 500:
            links.append(Link(label="Wikipedia", url=url))
    return links[:MAX_LINKS]


def _template() -> SourceRef:
    return SourceRef(type="derived", name=TEMPLATE, status="estimated")


# --- Money ------------------------------------------------------------------------------


def _fx(state: PlanState) -> Fx | None:
    """The rate used, with its date (§8.5); none when no conversion was needed."""
    fx = state["costs"].fx
    if fx is None or fx.base == fx.quote:
        return None
    return Fx.model_validate(
        {
            "from": fx.base,
            "to": fx.quote,
            "rate": fx.rate.value,
            "rate_date": fx.rate_date,
            "source": fx.rate.source,
        }
    )


def _budget(found: Estimate | None, state: PlanState) -> ItineraryBudget | None:
    """§8.5's lines and totals (BUD-01–03, BUD-07). None for Map-only trips (§8.7)."""
    if found is None:
        return None
    context, fx = state["context"], state["costs"].fx
    rate: Decimal | None = Decimal(1) if found.currency == context.currency else None
    if rate is None and fx is not None and fx.base != fx.quote:
        rate = fx.rate.value
    currency = context.currency if rate is not None else found.currency
    via = [fx.rate.source] if rate is not None and fx is not None and fx.base != fx.quote else []

    def money(amount: Amount, *, local: bool = True) -> Money:
        if local and rate is not None:
            amount = converted(amount, found.currency, currency, rate)
        low, typical, high = amount.parts()
        return Money(low_minor=low, typical_minor=typical, high_minor=high, currency=currency)

    lines = []
    for line in found.lines:
        if line.priced == 0 and line.unknown > 0:
            amount = Fact[Money](value=None, source=unavailable(CALCULATED, NO_PRICE))
        elif len(line.sources) == 1 and line.sources[0].type == "user_input":
            # TRIP-09: the traveller's own figure times days or people, shown as theirs.
            amount = Fact[Money](value=money(line.amount), source=line.sources[0])
        else:
            source = SourceRef(
                type="derived",
                name=FORMULAS[line.category],
                status="estimated",
                inputs=[*line.sources, *via],
            )
            amount = Fact[Money](value=money(line.amount), source=source)
        lines.append(BudgetLine(category=line.category, amount=amount, unknown_items=line.unknown))

    # The lines' sum in the trip's currency, so the breakdown adds up to it (T-129).
    total = (
        money(total_in(found, currency, rate), local=False)
        if rate is not None
        else money(found.total)
    )
    compared = rate is not None
    return ItineraryBudget(
        typical_minor=total.typical_minor,
        low_minor=total.low_minor,
        high_minor=total.high_minor,
        currency=currency,
        per_person_minor=_divide(total.typical_minor, context.travellers),
        remaining_minor=context.budget_minor - total.typical_minor if compared else None,
        utilisation=(
            round(total.typical_minor / context.budget_minor, 4)
            if compared and context.budget_minor > 0
            else None
        ),
        unknown_items=found.unknown,
        lines=lines,
        source=SourceRef(type="derived", name=CALCULATED, status="estimated"),
    )


def _divide(minor: int, by: int) -> int:
    return int((Decimal(minor) / Decimal(by)).to_integral_value(rounding=ROUND_HALF_UP))
