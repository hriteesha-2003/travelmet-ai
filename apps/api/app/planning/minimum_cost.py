"""The cheapest plan a destination allows at a stay tier (§19.1, PREF-03).

Used by the evaluation set to turn a budget level (tight, moderate, generous) into an
amount, and by the trip form to suggest one from a saved budget band (T-106). Both
rest on the same curated prices, so the form's "moderate" is the evaluation's.
"""

import math
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from app.modules.destinations.dataset import Dataset, Range
from app.modules.trips.options import ZERO_DECIMAL, BudgetBand, StayTier
from app.planning.nodes.costs import to_minor
from app.planning.rules import BUFFER_PCT

# §19.1: each budget band as a multiple of the minimum cost.
BAND_MULTIPLE: dict[BudgetBand, Decimal] = {
    "tight": Decimal("1.05"),
    "moderate": Decimal("1.3"),
    "generous": Decimal(2),
}


def minimum_cost(dataset: Dataset, *, days: int, travellers: int, tier: StayTier) -> int | None:
    """The cheapest any plan can be at this stay tier, in the destination's minor
    units: stay and food with the 10% buffer, as `app.planning.budget.estimate` gives
    `minimum`. A meal with no price is left out there too (counted as unknown, never
    guessed). None when the stay has no price: a level would rest on nothing."""
    nightly = getattr(dataset.stay, tier).per_room_night
    if not isinstance(nightly, Range):
        return None
    currency = dataset.currency
    rooms = math.ceil(travellers / max(dataset.stay.occupancy, 1))
    stay = to_minor(nightly.typical, currency) * days * rooms
    meals = getattr(dataset.meals, tier)
    prices = [getattr(meals, m) for m in ("breakfast", "lunch", "dinner")]
    known = [to_minor(p.typical, currency) for p in prices if isinstance(p, Range)]
    if not known:
        return None
    food = sum(m * travellers * days for m in known)
    base = Decimal(stay + food)
    return round_minor(base + base * Decimal(BUFFER_PCT) / 100)


def round_minor(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def band_amount(minimum: int, band: BudgetBand, currency: str) -> int:
    """A saved band as a budget to suggest (T-106): the band × the minimum cost, rounded
    up to a whole unit of the currency (₹13,001, not ₹13,000.65), so it never falls
    below the band."""
    unit = 1 if currency in ZERO_DECIMAL else 100
    units = Decimal(minimum) * BAND_MULTIPLE[band] / unit
    return int(units.to_integral_value(rounding=ROUND_CEILING)) * unit
