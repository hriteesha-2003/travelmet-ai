"""The planning graph's state (§10.6): what each node reads and writes.

`PlanState` is a TypedDict of Pydantic models. Each node returns only the keys it
writes; later tasks add theirs (draft T-123, issues and attempts T-124, version id
T-125, review decision T-130).

The checkpointer stores these models and revives exactly the classes in
`STATE_TYPES`. LangGraph's serializer rebuilds a model as `cls(**obj.model_dump())`
and, if that fails, quietly falls back to an unvalidated copy, so every class here
must survive that round trip unchanged (tests/unit/test_planning_state.py). No field
aliases, for that reason.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict

from app.core.provenance import Fact, SourceRef
from app.integrations.weather import WeatherResult
from app.modules.destinations.schemas import CoverageTier
from app.modules.itinerary.schemas import Money
from app.modules.trips.options import Currency, Interest, Pace, StayTier, Style, Transport
from app.planning.rules import PaceRules

Meal = Literal["breakfast", "lunch", "dinner"]


class _State(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SearchArea(_State):
    """Where research looks: a curated dataset's centre and radius, else the trip's
    coordinates and the default radius (the same area coverage was judged on)."""

    lat: float
    lon: float
    radius_m: int


class PlanContext(_State):
    """`load_context`: the trip as the graph plans it."""

    trip_id: str
    destination: str  # display name
    country_code: str
    tz: str
    tier: CoverageTier
    dataset_slug: str | None  # the curated dataset that prices and times this trip
    search: SearchArea
    dates: list[date]  # one per trip day, in order
    travellers: int
    budget_minor: int
    currency: Currency  # the trip's (the budget's) currency
    style: Style
    interests: list[Interest]
    pace: Pace
    stay_tier: StayTier  # also the meal tier
    transport: Transport
    notes: str | None  # the user's own words: scrubbed before any LLM sees them (T-123)
    rules: PaceRules
    costs_available: bool  # §8.7: Map-only trips are planned without prices


class Candidate(_State):
    """A place the Planner may choose, with what later steps need to know about it."""

    id: str  # "osm:way/123": the only way the Planner can refer to it
    name: str
    category: Literal["attraction", "food"]
    kind: str  # museum, fort, restaurant… (app/integrations/places.py)
    lat: float
    lon: float
    tags: dict[str, str]  # the OSM tags later steps read: opening_hours, fee, cuisine…
    also_ids: list[str]  # OSM objects merged into this one
    interest_tags: list[Interest]
    visit_min: Fact[int]  # typical minutes on site
    distance_m: int  # from the search centre, in a straight line
    score: float  # interest match and closeness (app/planning/rules.py)
    source: SourceRef  # OpenStreetMap


class Candidates(_State):
    """`research_places`: the candidate pools, best first."""

    attractions: list[Candidate]
    food: list[Candidate]
    found_attractions: int  # in the whole search area, before the pools were cut
    found_food: int
    radius_m: int
    retrieved_at: datetime


class FareRule(_State):
    """A taxi or auto-rickshaw fare: `base` covers the first `base_km`, then `per_km`."""

    base: Money
    base_km: Decimal
    per_km: Money


class EntryFee(_State):
    """An attraction's entry fee per person. Citizens and residents often pay less."""

    place_id: str
    domestic: Fact[Money]
    foreign: Fact[Money]


class Conversion(_State):
    """The rate from the destination's currency to the trip's (§8.5)."""

    base: Currency
    quote: Currency
    rate: Fact[Decimal]
    rate_date: date | None  # None for the same currency, or when unavailable


class CostEstimates(_State):
    """`cost_estimates`: the sourced prices the budget is calculated from (§8.5, T-125).
    Amounts are in the destination's currency; `fx` converts them."""

    currency: Currency | None  # None: no curated prices (Map-only)
    stay_per_room_night: Fact[Money]  # for the trip's stay tier
    room_occupancy: int  # travellers per room (§8.4)
    meals: dict[Meal, Fact[Money]]  # per person, for the trip's tier
    taxi: Fact[FareRule]
    auto_rickshaw: Fact[FareRule] | None  # None: not a mode in this city
    transit_ride: Fact[Money] | None  # None: no public transit data for this city
    transit_day_pass: Fact[Money] | None
    fees: list[EntryFee]  # one per attraction candidate
    fx: Conversion | None  # None: nothing to convert


class DayCluster(_State):
    """One trip day's share of the candidates (ids into `candidates`)."""

    day: int  # 1, 2, …
    date: date
    attractions: list[str]  # what the Planner may choose from, best first
    food: list[str]  # places to eat near them, nearest first; each on one day only
    # The day's best sights that fit its pace and the critic's travel checks, in visiting
    # order: proof the day can be planned within its limits, and a fallback order. The
    # Planner may choose others.
    suggested: list[str]
    visit_min: int  # of the suggested stops
    travel_min: int  # between them, by the trip's transport (legs ≤ 1.5 km walked)


class Clusters(_State):
    """`cluster_days`: one group of nearby candidates per trip day (§10.2)."""

    days: list[DayCluster]
    approximate: bool  # True: OSRM failed and travel times are straight-line estimates
    travel_source: SourceRef  # where the travel times came from (OSRM, or the estimate)


class PlanState(TypedDict, total=False):
    context: PlanContext
    candidates: Candidates
    weather: WeatherResult
    costs: CostEstimates
    clusters: Clusters


# Every model stored at the top of a state key; nested models are rebuilt by validation.
STATE_TYPES: tuple[type[BaseModel], ...] = (
    PlanContext,
    Candidates,
    WeatherResult,
    CostEstimates,
    Clusters,
)
