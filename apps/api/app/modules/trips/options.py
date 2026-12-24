"""The choices a trip form offers (TRIP-01). Shared with the web app via OpenAPI.

The blueprint fixes pace (relaxed, balanced, packed) and the stay tiers (budget,
mid-range, premium, §8.4). Styles, interests and transport modes are not listed
there; these are chosen from its examples and evaluation set (§19) and recorded
in ADR 0005. Interests become the Planner's "why" tags (PLAN-11).
"""

from typing import Literal, get_args

Pace = Literal["relaxed", "balanced", "packed"]
StayTier = Literal["budget", "mid_range", "premium"]
Style = Literal["cultural", "foodie", "outdoors", "budget", "family"]
Interest = Literal[
    "history", "culture", "art", "food", "nature", "shopping", "photography", "nightlife"
]
Transport = Literal["walking", "public_transit", "taxi", "mixed"]

# ISO 4217 codes with ECB reference rates, the set Frankfurter serves (DATA-06).
# A Literal, so the list is in the OpenAPI contract and the web app's types.
# Each has 2 minor-unit digits except those in ZERO_DECIMAL.
# Checked against Frankfurter's /currencies on 2026-12-16 (T-211): BGN removed, as the
# ECB stopped publishing it after Bulgaria joined the euro. test_fx.py pins the list.
Currency = Literal[
    "AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD",
    "HUF", "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD",
    "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
]  # fmt: skip
CURRENCIES = frozenset(get_args(Currency))
ZERO_DECIMAL = frozenset({"ISK", "JPY", "KRW"})

# How much room the budget leaves, as in the evaluation set (§19.1): a multiple of the
# cheapest plan at the chosen stay tier (app/planning/minimum_cost.py). Saved as a
# preference (PREF-01); the trip form turns it into an amount where prices exist.
BudgetBand = Literal["tight", "moderate", "generous"]

# D-24, TRIP-10 (T-215): trips are 1–7 days; 8–14 only when LONG_TRIPS_ENABLED is on,
# which needs a documented evaluation run (app/evaluation/long_trips.py). MAX_DAYS is
# the hard cap every stored shape allows; the trip rules apply the server's limit.
MIN_DAYS, P0_MAX_DAYS, MAX_DAYS = 1, 7, 14
MIN_TRAVELLERS, MAX_TRAVELLERS = 1, 10
MAX_NOTES = 500
MAX_INTERESTS = 5
MAX_MONTHS_AHEAD = 18
