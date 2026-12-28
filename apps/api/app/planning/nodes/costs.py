"""Cost estimates (§10.2, §8.5): curated or web prices and the exchange rate → `costs`.

Rates per category (stay, meals, local transport) for the trip's tier, an entry fee
per attraction candidate, and the conversion to the trip's currency. The budget
formulas themselves belong to the budget step (T-125).

Never fails the job (§17): a value the dataset doesn't have stays unavailable with
its reason; a destination without curated prices (Map-only) gets every value
unavailable (`no_cost_data`), unless the traveller gave their own (TRIP-09) or web pages
have some (ADR 0078, app/planning/web_prices.py); a failed exchange rate keeps
the local currency and marks the conversion unavailable.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, cast

from langgraph.runtime import Runtime

from app.core.provenance import Fact, SourceRef, unavailable
from app.integrations.base import Unavailable
from app.integrations.fx import NAME as FX_NAME
from app.modules.destinations.dataset import Dataset, Range, Taxi, Value, curated_source
from app.modules.destinations.dataset import Unavailable as Missing
from app.modules.itinerary.schemas import Money, WebRates
from app.modules.trips.options import ZERO_DECIMAL, Currency, StayTier
from app.planning.deps import PlanDeps, Rates, step
from app.planning.state import (
    Candidate,
    Candidates,
    Conversion,
    CostEstimates,
    EntryFee,
    FareRule,
    Meal,
    PlanContext,
    PlanState,
    UserCosts,
)
from app.planning.web_prices import NO_WEB_PRICE, PAID_KINDS, WEB, find_prices

NODE = "estimate_costs"
MEALS: tuple[Meal, ...] = ("breakfast", "lunch", "dinner")
NO_COST_DATA = "no_cost_data"  # Map-only: no curated prices for this destination
NO_FEE_DATA = "no_fee_data"
ROOM_OCCUPANCY = 2  # §8.4: adults per room


async def estimate_costs(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    context, candidates = state["context"], state["candidates"]
    web = _uses_web(deps, context)
    started = "Searching the web for prices" if web else "Estimating costs from our price index"
    async with step(deps, NODE, started):  # §S6
        costs = await estimate(deps, context, candidates)
    await deps.job.progress.node("completed", NODE, *summary(costs, context))
    return {"costs": costs}


async def estimate(deps: PlanDeps, context: PlanContext, candidates: Candidates) -> CostEstimates:
    services = deps.services
    dataset = None
    if context.costs_available and context.dataset_slug:
        dataset = await services.destinations.dataset(context.dataset_slug)
    if dataset is None and _uses_web(deps, context):
        found = await _from_the_web(deps, context, candidates.attractions)
        if found is not None:
            return found
    if dataset is None:
        return no_cost_data(
            candidates.attractions, user_costs(context.cost_assumptions, context.currency)
        )

    currency = cast(Currency, dataset.currency)  # a supported currency: checked on load
    fx = await _conversion(services.rates, currency, context.currency)
    return cost_estimates(
        dataset, context.stay_tier, candidates.attractions, fx=fx, now=services.clock()
    )


def cost_estimates(
    dataset: Dataset,
    stay_tier: StayTier,
    attractions: Sequence[Candidate],
    *,
    fx: Conversion | None,
    now: datetime,
) -> CostEstimates:
    """The dataset's prices for a stay tier, in its currency. Pure: the planner uses it,
    and so does an edit, which recalculates the budget with no LLM (T-202, BUD-04)."""
    currency = cast(Currency, dataset.currency)
    source = curated_source(
        type="cost_index",
        name=f"{dataset.name} cost index",
        reviewed_at=dataset.reviewed_at,
        now=now,
    )
    stay = getattr(dataset.stay, stay_tier)
    meals = getattr(dataset.meals, stay_tier)
    transport = dataset.transport
    transit = transport.transit
    fees = _fees_by_place(dataset)
    return CostEstimates(
        currency=currency,
        stay_per_room_night=_money(stay.per_room_night, currency, source),
        room_occupancy=dataset.stay.occupancy,
        meals={meal: _money(getattr(meals, meal), currency, source) for meal in MEALS},
        taxi=_fare(transport.taxi, currency, source),
        auto_rickshaw=(
            _fare(transport.auto_rickshaw, currency, source) if transport.auto_rickshaw else None
        ),
        transit_ride=_money(transit.per_ride, currency, source) if transit else None,
        transit_day_pass=(
            _money(transit.day_pass, currency, source) if transit and transit.day_pass else None
        ),
        fees=[_entry_fee(c, fees, currency, source) for c in attractions],
        fx=fx,
    )


def _uses_web(deps: PlanDeps, context: PlanContext) -> bool:
    """ADR 0078: only without curated prices, and never over the traveller's own figures."""
    return (
        deps.services.web_search is not None
        and not context.dataset_slug
        and not any(v is not None for v in (context.cost_assumptions or {}).values())
    )


async def _from_the_web(
    deps: PlanDeps, context: PlanContext, attractions: list[Candidate]
) -> CostEstimates | None:
    services = deps.services
    assert services.web_search is not None
    paid = [
        c for c in attractions
        if c.tags.get("fee") != "no" and (c.kind in PAID_KINDS or c.tags.get("fee"))
    ]  # fmt: skip
    found = await find_prices(
        services.web_search,
        destination=context.destination,
        country=context.country,
        country_code=context.country_code,
        stay_tier=context.stay_tier,
        sights=[(c.id, c.name) for c in paid],
    )
    if found is None:
        return None
    fx = await _conversion(services.rates, found.rates.currency, context.currency)
    return web_costs(found.rates, found.fees, attractions, fx=fx)


def web_costs(
    rates: WebRates,
    fees: Mapping[str, tuple[Fact[Money], Fact[Money]]],
    attractions: Sequence[Candidate],
    *,
    fx: Conversion | None,
) -> CostEstimates:
    """ADR 0078: web prices in the shape the budget reads. Pure, so an edit uses it too."""
    currency, base, per_km = rates.currency, rates.taxi_base, rates.taxi_per_km
    missing = SourceRef(type="web", name=WEB, status="estimated")  # names the missing fees
    return CostEstimates(
        currency=currency,
        stay_per_room_night=rates.stay_per_room_night,
        room_occupancy=rates.room_occupancy,
        meals=dict(rates.meals),
        taxi=Fact[FareRule](
            value=FareRule(base=base.value, base_km=Decimal(0), per_km=per_km.value)
            if base.value and per_km.value
            else None,
            source=per_km.source if base.value else unavailable(base.source.name, NO_WEB_PRICE),
        ),
        auto_rickshaw=None,
        transit_ride=None,
        transit_day_pass=None,
        car_day=rates.taxi_per_day,
        fees=[
            EntryFee(place_id=c.id, domestic=fees[c.id][0], foreign=fees[c.id][1])
            if c.id in fees
            else _entry_fee(c, {}, currency, missing)
            for c in attractions
        ],
        fx=fx,
        web_rates=rates,
    )


YOUR_ESTIMATE = "Your estimate"  # §8.2's label for user_input


def user_costs(given: dict[str, int | None] | None, currency: Currency) -> UserCosts | None:
    """TRIP-09: the traveller's own figures (minor units of the trip's currency), as
    `user_input` facts; None when they gave none."""
    if not given:
        return None

    def fact(key: str, what: str) -> Fact[Money] | None:
        minor = given.get(key)
        if minor is None:
            return None
        money = Money(low_minor=minor, typical_minor=minor, high_minor=minor, currency=currency)
        source = SourceRef(type="user_input", name=f"{YOUR_ESTIMATE}: {what}", status="estimated")
        return Fact[Money](value=money, source=source)

    return UserCosts(
        currency=currency,
        stay_per_night=fact("stay_per_night_minor", "Stay per night × days"),
        food_per_person_day=fact(
            "food_per_person_day_minor", "Food per person per day × travellers × days"
        ),
        transport_per_day=fact("transport_per_day_minor", "Local transport per day × days"),
    )


def no_cost_data(
    attractions: list[Candidate], assumptions: UserCosts | None = None
) -> CostEstimates:
    """§8.7 Map-only: planned without prices; the budget says it cannot estimate, or,
    with the traveller's own estimates (TRIP-09), adds those up."""
    missing = Fact[Money](value=None, source=unavailable("Cost index", NO_COST_DATA))
    # A meal's own source, so a meal stop can still be told from a sight (recost.py).
    no_meal_price = Fact[Money](value=None, source=unavailable("Meal prices", NO_COST_DATA))
    return CostEstimates(
        currency=None,
        stay_per_room_night=missing,
        room_occupancy=ROOM_OCCUPANCY,
        meals=dict.fromkeys(MEALS, no_meal_price),
        taxi=Fact[FareRule](value=None, source=missing.source),
        auto_rickshaw=None,
        transit_ride=None,
        transit_day_pass=None,
        fees=[EntryFee(place_id=c.id, domestic=missing, foreign=missing) for c in attractions],
        fx=None,
        assumptions=assumptions,
    )


def summary(costs: CostEstimates, context: PlanContext) -> tuple[str, dict[str, Any]]:
    if costs.currency is None and costs.assumptions is not None:
        return "No price data for this destination; using your own estimates", {
            "costs": "user_input"
        }
    if costs.currency is None:
        return "No price data for this destination; costs will show as unavailable", {
            "costs": "unavailable"
        }
    # The planning screen's wording (§S6): "{n} items priced, {m} unavailable". An item
    # is a stay rate, a meal, a way of getting around, or a sight's entry fee.
    rates: list[Fact[Any]] = [costs.stay_per_room_night, *costs.meals.values(), costs.taxi]
    rates += [r for r in (costs.auto_rickshaw, costs.transit_ride, costs.transit_day_pass) if r]
    known = [r.value is not None for r in rates]
    known += [f.domestic.value is not None or f.foreign.value is not None for f in costs.fees]
    priced, missing = sum(known), len(known) - sum(known)
    fx = costs.fx
    converted = fx is not None and fx.rate.value is not None
    message = f"{priced} items priced, {missing} unavailable"
    if costs.web_rates is not None:
        message = f"{priced} prices found on the web, {missing} unavailable"
    if not converted:
        message += f"; conversion to {context.currency} unavailable"
    return message, {
        "costs": "estimated",
        "currency": costs.currency,
        "priced": priced,
        "unavailable": missing,
        "fx": "available" if converted else "unavailable",
    }


def to_minor(amount: Decimal, currency: str) -> int:
    """Major units to minor units (paise, cents), rounded half up; yen has none."""
    scale = Decimal(1) if currency in ZERO_DECIMAL else Decimal(100)
    return int((amount * scale).to_integral_value(rounding=ROUND_HALF_UP))


def _range(value: Range, currency: Currency) -> Money:
    return Money(
        low_minor=to_minor(value.low, currency),
        typical_minor=to_minor(value.typical, currency),
        high_minor=to_minor(value.high, currency),
        currency=currency,
    )


def _money(value: Value, currency: Currency, source: SourceRef) -> Fact[Money]:
    if isinstance(value, Missing):
        return Fact[Money](value=None, source=unavailable(source.name, value.unavailable))
    return Fact[Money](value=_range(value, currency), source=source)


def _fare(taxi: Taxi, currency: Currency, source: SourceRef) -> Fact[FareRule]:
    rule = FareRule(
        base=_range(taxi.base, currency), base_km=taxi.base_km, per_km=_range(taxi.per_km, currency)
    )
    return Fact[FareRule](value=rule, source=source)


def _fees_by_place(dataset: Dataset) -> dict[str, tuple[Value, Value]]:
    return {osm_id: (fee.domestic, fee.foreign) for fee in dataset.fees for osm_id in fee.osm_ids}


def _entry_fee(
    place: Candidate,
    fees: dict[str, tuple[Value, Value]],
    currency: Currency,
    source: SourceRef,
) -> EntryFee:
    found = next((fees[i] for i in (place.id, *place.also_ids) if i in fees), None)
    if found is not None:
        domestic, foreign = found
        return EntryFee(
            place_id=place.id,
            domestic=_money(domestic, currency, source),
            foreign=_money(foreign, currency, source),
        )
    if place.tags.get("fee") == "no":  # OpenStreetMap says entry is free
        free = Fact[Money](
            value=Money(low_minor=0, typical_minor=0, high_minor=0, currency=currency),
            source=place.source,
        )
        return EntryFee(place_id=place.id, domestic=free, foreign=free)
    missing = Fact[Money](value=None, source=unavailable(source.name, NO_FEE_DATA))
    return EntryFee(place_id=place.id, domestic=missing, foreign=missing)


async def _conversion(rates: Rates, base: Currency, quote: Currency) -> Conversion:
    rate = await rates.rate(base, quote)
    if isinstance(rate, Unavailable):
        return Conversion(
            base=base,
            quote=quote,
            rate=Fact[Decimal](value=None, source=unavailable(FX_NAME, rate.reason)),
            rate_date=None,
        )
    return Conversion(
        base=base,
        quote=quote,
        rate=Fact[Decimal](value=rate.rate, source=rate.source),
        rate_date=rate.rate_date,
    )
