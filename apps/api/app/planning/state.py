"""The planning graph's state (§10.6): what each node reads and writes.

`PlanState` is a TypedDict of Pydantic models. Each node returns only the keys it
writes; later tasks add theirs (version id T-125, review decision T-130).

The checkpointer stores these models and revives exactly the classes in
`STATE_TYPES`. LangGraph's serializer rebuilds a model as `cls(**obj.model_dump())`
and, if that fails, quietly falls back to an unvalidated copy, so every class here
must survive that round trip unchanged (tests/unit/test_planning_state.py). No field
aliases, for that reason.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.core.provenance import Fact, SourceRef
from app.integrations.routing import Matrix
from app.integrations.weather import WeatherResult
from app.modules.destinations.schemas import CoverageTier
from app.modules.itinerary.schemas import (
    CheckName,
    ClockTime,
    Money,
    Severity,
    Slot,
    VersionStatus,
    WebRates,
)
from app.modules.itinerary.schemas import Day as ItineraryDay
from app.modules.itinerary.schemas import Issue as ItineraryIssue
from app.modules.trips.options import (
    MAX_DAYS,
    Currency,
    Interest,
    Pace,
    StayTier,
    Style,
    Transport,
)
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
    country: str | None = None  # its name, for web searches (ADR 0078)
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
    # TRIP-09: the traveller's estimates (minor units of `currency`), when they gave any.
    cost_assumptions: dict[str, int | None] | None = None
    # PERS-02 (T-307): kinds of place the traveller's ratings agree on, 2+ places each.
    more_of: list[str] = Field(default_factory=list)
    less_of: list[str] = Field(default_factory=list)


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
    score: float  # interest match, closeness and learned signals (app/planning/rules.py)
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


class UserCosts(_State):
    """TRIP-09 (T-214): the traveller's own estimates, for a trip with no price index,
    in the trip's currency. A figure left out is None, and its line is unavailable."""

    currency: Currency
    stay_per_night: Fact[Money] | None  # the whole group
    food_per_person_day: Fact[Money] | None
    transport_per_day: Fact[Money] | None  # the whole group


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
    # ADR 0078: hiring a car with a driver for a day, used when there is no taxi fare.
    car_day: Fact[Money] | None = None
    fees: list[EntryFee]  # one per attraction candidate
    fx: Conversion | None  # None: nothing to convert
    assumptions: UserCosts | None = None  # Map-only with the traveller's own estimates
    web_rates: WebRates | None = None  # ADR 0078: the web prices these came from


class RouteTable(_State):
    ids: list[str]  # the matrix's points, in order
    matrix: Matrix  # OSRM's answer, or its labelled straight-line estimate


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
    # Road distance and time between every pair of the day's places (sights, then food,
    # in `ids` order): what the critic and the budget measure the day's legs with, so
    # they never call OSRM themselves (§10.2).
    routes: RouteTable


class Clusters(_State):
    """`cluster_days`: one group of nearby candidates per trip day (§10.2)."""

    days: list[DayCluster]
    approximate: bool  # True: OSRM failed and travel times are straight-line estimates
    travel_source: SourceRef  # where the travel times came from (OSRM, or the estimate)


# --- The Planner's answer (§10.3) ----------------------------------------------------
# Ids, slots, start times and short text only: never prices, distances, durations,
# opening hours or descriptions, which Python adds from sourced data (T-125).

OFFERED = "offered"  # validation context key: the ids the request offered (PLAN-04)
NOT_OFFERED = "not one of the candidates offered; use an id from that day's lists"

Title = Annotated[str, Field(min_length=1, max_length=60)]
WhyText = Annotated[str, Field(min_length=1, max_length=140)]


class DraftSlot(_State):
    slot: Slot
    place_id: str = Field(max_length=100)
    start: ClockTime
    why_tag: Interest  # one of the trip's interests (PLAN-11; the critic checks, T-124)
    why: WhyText

    @field_validator("place_id")
    @classmethod
    def _offered(cls, value: str, info: ValidationInfo) -> str:
        """PLAN-04: an id the request did not offer is rejected when the answer is read,
        so the one schema repair (T-118) can name it by path. Stored drafts are rebuilt
        without a context and skip this; the critic checks every draft again (T-124)."""
        offered = (info.context or {}).get(OFFERED)
        if offered is not None and value not in offered:
            raise ValueError(NOT_OFFERED)  # names no value: problem lists never echo input
        return value


class DraftDay(_State):
    day: int = Field(ge=1, le=MAX_DAYS)
    title: Title
    slots: list[DraftSlot] = Field(min_length=1, max_length=12)


# What the model must return. Its JSON schema is the output schema; prompt.py narrows
# the ids, tags and day numbers to the request's own. (A comment, not a docstring: a
# docstring would become the schema's description and be sent to the model.)
class PlannerAnswer(_State):
    days: list[DraftDay] = Field(min_length=1, max_length=MAX_DAYS)


WhyFrom = Literal["model", "template"]  # who wrote a why line (§10.4: the critic's template)


class PlannedStop(_State):
    slot: Slot
    place_id: str
    start: ClockTime
    why_tag: Interest
    why: str
    why_from: WhyFrom = "model"


class PlannedDay(_State):
    day: int
    title: str
    slots: list[PlannedStop]  # in time order once the critic has run
    attempt: int  # the Planner attempt that wrote this day


class Draft(_State):
    """`planner`, then `validate`: the plan so far. A revision replaces only the days it
    re-planned; the critic's auto-fixes change the stops in place (§10.4)."""

    days: list[PlannedDay]
    attempt: int = Field(ge=1, le=3)  # the latest attempt whose answer was used (§10.5)
    repaired: bool  # that attempt's first answer broke the schema and its repair passed
    provider: str
    model: str


class Attempts(_State):
    """`planner`: how many Planner attempts have run (§10.5, at most 3)."""

    made: int = Field(ge=1, le=3)
    invalid: int  # attempts whose answer broke the schema even after its repair (§17)
    last_ok: bool  # the latest attempt produced an answer


class Finding(_State):
    """One deterministic check's result (§10.4). Becomes an `Issue` on the version."""

    check: CheckName
    severity: Severity
    day: int | None  # None: the whole trip (budget)
    place_id: str | None = None
    message: str = Field(min_length=1, max_length=300)


class Fix(_State):
    """What an auto-fix changed (PLAN-14), for the "{n} issues fixed" message."""

    check: CheckName
    day: int | None
    message: str


class Critique(_State):
    """`validate`: what is left after auto-fix, and what the Planner must re-plan."""

    findings: list[Finding]  # every check, after the fixes
    fixes: list[Fix]  # in this run
    replan: list[int]  # days with critical issues a revision can fix


class Saved(_State):
    """`save_version`: the itinerary version this run stored (T-125)."""

    version_id: str
    version: int = Field(ge=1)
    status: VersionStatus


class ReviewDecision(_State):
    """`human_review`: the user's decision, passed in when the graph resumes (T-130)."""

    version_id: str
    # A review job applies only these; "request changes" is a regeneration (T-212).
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)
    acknowledged_issues: bool
    decided_at: datetime
    job_id: str  # the resume_review job carrying it


class Outcome(_State):
    """`apply_decision`: where the version and the trip ended up (§11.2)."""

    version_status: VersionStatus
    trip_status: Literal["draft", "approved"]


class Regeneration(_State):
    """`load_context`, for a regeneration (PLAN-09): the version it starts from.

    `draft` is that version as the Planner's draft, so a first request re-plans only
    the `targets`, like a revision (§10.5): one day (T-205) or all (T-206). `days` are
    the version's own days: every other day is saved exactly as it was. `pins` are
    each target day's pinned stops, kept. `modifier` is a whole-trip wish (T-206).
    """

    version_id: str
    version: int
    targets: list[int]
    draft: list[PlannedDay]
    days: list[ItineraryDay]
    issues: list[ItineraryIssue]
    pins: dict[int, list[PlannedStop]]
    modifier: Literal["cheaper", "more_relaxed", "more_attractions"] | None = None
    # T-212: the traveller's "request changes" note, for the Planner, as data.
    note: str | None = None

    @property
    def pinned(self) -> list[PlannedStop]:
        return [p for stops in self.pins.values() for p in stops]


class PlanState(TypedDict, total=False):
    context: PlanContext
    candidates: Candidates
    weather: WeatherResult
    costs: CostEstimates
    clusters: Clusters
    draft: Draft
    attempts: Attempts
    issues: Critique
    saved: Saved
    review: ReviewDecision
    outcome: Outcome
    regeneration: Regeneration


# Every model stored at the top of a state key; nested models are rebuilt by validation.
STATE_TYPES: tuple[type[BaseModel], ...] = (
    PlanContext,
    Candidates,
    WeatherResult,
    CostEstimates,
    Clusters,
    Draft,
    Attempts,
    Critique,
    Saved,
    ReviewDecision,
    Outcome,
    Regeneration,
)
