"""The itinerary version document (blueprint §11.4, T-112, ITIN-11, DATA-09).

One `ItineraryVersion` is one stored plan. Every factual value in it is a `Fact`
({value, source}); the only words the model writes are `Prose` (day titles, "why"
lines). The Planner returns place IDs and slot times only (§10.3); Python fills the
rest from sourced data, and these models refuse anything that breaks that rule.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.licences import allowed_licence
from app.core.provenance import (
    Fact,
    Prose,
    SourceRef,
    check_value_matches_source,
)
from app.modules.trips.options import MAX_DAYS, Currency, Interest

Slot = Literal["morning", "afternoon", "evening"]
LegMode = Literal["walk", "drive", "transit", "taxi"]
VersionStatus = Literal["proposed", "needs_review", "approved", "rejected", "superseded"]  # §11.2
REVIEWABLE: tuple[VersionStatus, ...] = ("proposed", "needs_review")
Decision = Literal["approve", "reject", "request_changes"]  # request_changes: T-212
CreatedFrom = Literal["generation", "edit", "assistant", "restore"]
Severity = Literal["info", "warning", "critical"]
CheckName = Literal[  # §10.4
    "invalid_place_id",
    "schema",
    "consistency",
    "duplicate_attraction",
    "budget",
    "schedule_feasibility",
    "excessive_travel",
    "opening_hours",
    "meal_period",
    "why_line",
]
ClockTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]  # "09:30"
Minor = Annotated[int, Field(ge=0)]  # money in minor units (paise, cents)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Money(_Strict):
    """A price as a range, in minor units. `low <= typical <= high` (§8.5)."""

    low_minor: Minor
    typical_minor: Minor
    high_minor: Minor
    currency: Currency

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.low_minor <= self.typical_minor <= self.high_minor:
            raise ValueError("a price needs low <= typical <= high")
        return self


class Weather(_Strict):
    t_max_c: float = Field(ge=-90, le=60)
    t_min_c: float | None = Field(default=None, ge=-90, le=60)
    rain_prob: int | None = Field(default=None, ge=0, le=100)  # percent


class Place(_Strict):
    id: str = Field(pattern=r"^[a-z_]+:[A-Za-z0-9/_.\-]+$")  # e.g. "osm:way/123"
    name: Fact[str]
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    # What kind of place, from its OSM tags (museum, fort, restaurant…: the kinds in
    # app/integrations/places.py). Kept so a rating can say what it was about (PERS-01,
    # T-306). None in plans made before it was recorded.
    kind: str | None = Field(default=None, max_length=40)


class Why(Prose):
    """The one-line reason a place is here. `tag` must be one of the trip's interests."""

    tag: Interest


class Leg(_Strict):
    """The hop from the previous stop (§8.5, MAP-06)."""

    mode: LegMode
    km: Fact[float]
    min: Fact[int]


class Link(_Strict):
    label: str = Field(min_length=1, max_length=60)
    url: str = Field(pattern=r"^https?://", max_length=500)


class Description(_Strict):
    """About the place (DATA-03): Wikipedia's excerpt or Wikidata's short description,
    never edited by the LLM. Its source carries the licence and link (§8.9)."""

    text: str = Field(min_length=1, max_length=700)
    source: SourceRef


class Photo(_Strict):
    """A Commons photo whose licence is on the allowlist (DATA-11), with its credit."""

    url: str = Field(pattern=r"^https://upload\.wikimedia\.org/", max_length=1000)
    file_page: str = Field(pattern=r"^https://commons\.wikimedia\.org/", max_length=1000)
    author: str = Field(min_length=1, max_length=200)
    licence: str = Field(min_length=1, max_length=60)
    source: SourceRef

    @model_validator(mode="after")
    def _allowed(self) -> Self:
        if allowed_licence(self.licence) is None or self.source.type != "wikimedia_commons":
            raise ValueError("only a Commons photo under an allowlisted licence can be kept")
        return self


class Activity(_Strict):
    id: str = Field(pattern=r"^act_[A-Za-z0-9]+$")
    slot: Slot
    start: ClockTime
    pinned: bool = False
    place: Place
    duration_min: Fact[int]
    cost: Fact[Money]
    why: Why
    leg_from_previous: Leg | None = None  # none for the first stop of a day
    links: list[Link] = Field(default_factory=list, max_length=5)
    # The user's own note (ITIN-04): typed by them, shown as theirs, never sent to the LLM.
    note: str | None = Field(default=None, max_length=300)
    description: Description | None = None  # T-207, when the place links to Wikidata
    photo: Photo | None = None  # T-207, only under an allowlisted licence


class Alternative(_Strict):
    """A place the planner found but didn't use, ready to replace a stop (T-204, ITIN-05).

    Built by the planner from its candidates (app/planning/version.py), with the same
    sources a stop would have. A meal's price follows the slot it goes into, so food
    has no fee here.
    """

    place: Place
    category: Literal["attraction", "food"]
    duration_min: Fact[int]
    fee: Fact[Money] | None = None  # attractions: the entry fee per person
    why: Why
    links: list[Link] = Field(default_factory=list, max_length=5)


class CandidatePool(_Strict):
    """`trip_candidates`: the latest generation's unused places, and the meal prices."""

    trip_id: str
    user_id: str
    job_id: str
    places: list[Alternative]
    meals: dict[str, Fact[Money]]
    saved_at: datetime


class DayRoute(_Strict):
    """The day's line through its stops in order, for the map (MAP-02, T-125)."""

    coordinates: list[tuple[float, float]] = Field(min_length=2)  # [lon, lat], GeoJSON order
    approximate: bool  # straight segments between stops: draw dashed (MAP-06)
    source: SourceRef  # OSRM, or the straight-line estimate with its reason


class Day(_Strict):
    day: int = Field(ge=1, le=MAX_DAYS)
    date: date
    title: Prose
    weather: Fact[Weather]
    notes: list[Fact[str] | Prose] = Field(default_factory=list)  # ITIN-10: templates
    slots: list[Activity]
    route: DayRoute | None = None  # none for a day with fewer than two stops


class Fx(_Strict):
    """The rate used to convert local prices to the trip currency, with its date (DATA-06)."""

    from_: Currency = Field(alias="from")
    to: Currency
    rate: Decimal | None = Field(default=None, gt=0)
    rate_date: date | None = None  # the day the rate was published (§8.5)
    source: SourceRef

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _rate_matches_source(self) -> Self:
        check_value_matches_source(self.rate, self.source)
        return self


class WebRates(_Strict):
    """ADR 0078: the prices read from web pages that this version's budget uses, for a
    destination with no price index. Kept with the version, so an edit works its budget out
    again from the same prices. In the destination's currency; entry fees are on the stops."""

    currency: Currency
    stay_per_room_night: Fact[Money]  # for the trip's stay tier
    room_occupancy: int = Field(ge=1)
    meals: dict[Literal["breakfast", "lunch", "dinner"], Fact[Money]]  # per person
    taxi_base: Fact[Money]  # both are needed: a fare per km alone makes short rides too cheap
    taxi_per_km: Fact[Money]
    taxi_per_day: Fact[Money]  # one car with a driver: used when the fare isn't known


BudgetCategory = Literal["stay", "food", "transport", "activities", "buffer"]  # §8.5


class BudgetLine(_Strict):
    """One §8.5 line (BUD-01, BUD-03). `amount` is unavailable when nothing in the line
    has a price; otherwise it is what is known, with `unknown_items` left out."""

    category: BudgetCategory
    amount: Fact[Money]
    unknown_items: int = Field(ge=0)


class ItineraryBudget(_Strict):
    """Totals, all `derived` in Python. Unknown lines are counted, never guessed (§8.5).

    In the trip's currency; in the destination's when there is no rate (§17 "FX
    unavailable"), and then `remaining_minor` and `utilisation` are None: the trip's
    budget can't be compared with it.
    """

    typical_minor: Minor
    low_minor: Minor
    high_minor: Minor
    currency: Currency
    per_person_minor: Minor
    remaining_minor: int | None  # negative when over budget
    utilisation: float | None = Field(ge=0)  # typical / trip budget; above 1 means over
    unknown_items: int = Field(ge=0)
    lines: list[BudgetLine] = Field(default_factory=list)
    source: SourceRef | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.low_minor <= self.typical_minor <= self.high_minor:
            raise ValueError("a budget needs low <= typical <= high")
        return self


class Issue(_Strict):
    """A finding from the deterministic critic (§10.4), shown on the review screen."""

    check: CheckName
    severity: Severity
    day: int | None = Field(default=None, ge=1, le=MAX_DAYS)
    message: str = Field(min_length=1, max_length=300)


class Generation(_Strict):
    job_id: str
    provider: str
    model: str
    attempts: int = Field(ge=1, le=3)  # Planner attempts: first try plus 2 revisions (§10.5)


class Review(_Strict):
    """The user's decision on a version (§10.6, ITIN-02, ITIN-03, T-130)."""

    decision: Decision
    note: str | None = Field(default=None, max_length=500)
    acknowledged_issues: bool = False  # ticked "I understand these issues"
    decided_at: datetime
    job_id: str  # the resume_review job that applied it
    thread_expired: bool = False  # applied directly: the graph's checkpoints had expired


class DerivedFrom(_Strict):
    """The version an edit, restore or assistant change started from (§11.3, T-201)."""

    version_id: str
    version: int = Field(ge=1)


class ItineraryVersion(_Strict):
    trip_id: str
    user_id: str
    version: int = Field(ge=1)
    status: VersionStatus
    created_from: CreatedFrom = "generation"
    created_at: datetime | None = None
    updated_at: datetime | None = None  # last status change (review, supersede)
    fx: Fx | None = None  # absent when no conversion was needed
    days: list[Day] = Field(min_length=1, max_length=MAX_DAYS)
    budget: ItineraryBudget | None  # None: no prices for this destination (Map-only, §8.7)
    web_rates: WebRates | None = None  # ADR 0078: set when its prices came from the web
    issues: list[Issue] = Field(default_factory=list)
    generation: Generation | None = None  # absent for edits and restores
    derived_from: DerivedFrom | None = None  # set for edits, restores and assistant changes
    # Counts edits made in place, so two at once can't overwrite each other (T-201).
    revision: int = Field(default=0, ge=0)
    review: Review | None = None  # set when the user approves or rejects it

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        numbers = [d.day for d in self.days]
        if numbers != list(range(1, len(self.days) + 1)):
            raise ValueError("days must be numbered 1, 2, 3, ... in order")
        dates = [d.date for d in self.days]
        if any((b - a).days != 1 for a, b in zip(dates, dates[1:], strict=False)):
            raise ValueError("days must fall on consecutive dates")
        ids = [a.id for d in self.days for a in d.slots]
        if len(ids) != len(set(ids)):
            raise ValueError("activity ids must be unique within a version")
        if self.fx and self.budget:
            converted = self.fx.rate is not None
            if self.budget.currency != (self.fx.to if converted else self.fx.from_):
                raise ValueError(
                    "the budget is in the trip currency, or the local one with no rate"
                )
            if not converted and self.budget.remaining_minor is not None:
                raise ValueError("with no rate the budget can't be compared")
        if self.status == "needs_review" and not any(i.severity == "critical" for i in self.issues):
            raise ValueError("needs_review means a critical issue is still open")
        if self.status == "proposed" and any(i.severity == "critical" for i in self.issues):
            raise ValueError("a critical issue blocks 'proposed' (§10.4)")
        decided = {"approved": "approve", "rejected": "reject", "superseded": "approve"}
        expected = decided.get(self.status)
        if (self.review.decision if self.review else None) != expected:
            raise ValueError(f"a {self.status} version needs a matching review, or none")
        critical = any(i.severity == "critical" for i in self.issues)
        if self.review and self.review.decision == "approve" and critical:
            if not self.review.acknowledged_issues:
                raise ValueError("approving open critical issues needs their acknowledgement")
        return self


# --- The API's shapes (§12.2, T-130) ---------------------------------------------------


class VersionRead(ItineraryVersion):
    """`GET /versions/{vid}`: the whole version."""

    id: str


class IssueCounts(BaseModel):
    critical: int
    warning: int
    info: int


class VersionChanges(BaseModel):
    """What a version changed from the one it came from (S12, T-209), worked out in code
    from the two plans: never written by the model."""

    compared_with: int  # the version number it is compared with
    days_changed: list[int]  # days whose stops, order or times differ
    stops_added: int  # places in this version and not in that one
    stops_removed: int  # places in that one and not in this
    typical_delta_minor: int | None  # this typical total minus that one; None if either lacks one


class VersionSummary(BaseModel):
    """One row of `GET /trips/{id}/versions`, newest first."""

    id: str
    version: int
    status: VersionStatus
    created_from: CreatedFrom
    created_at: datetime | None
    issues: IssueCounts
    # T-209 (S12): where it came from, what it costs, and what changed.
    derived_from: DerivedFrom | None = None
    stops: int = 0
    typical_minor: int | None = None
    currency: str | None = None
    changes: VersionChanges | None = None  # None for the first version


class VersionList(BaseModel):
    items: list[VersionSummary]


class ReviewRequest(BaseModel):
    """`POST /versions/{vid}/review` (§12.2). `request_changes` (T-212) needs a note."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "request_changes"]
    note: str | None = Field(default=None, max_length=500)
    # T-212: with request_changes, the days to plan again (default: every day).
    days: list[int] | None = Field(default=None, min_length=1, max_length=MAX_DAYS)
    # Required to approve a `needs_review` version (ITIN-03): "I understand these issues".
    acknowledge_issues: bool = False

    @model_validator(mode="after")
    def _days_go_with_changes(self) -> Self:
        if self.days is not None and self.decision != "request_changes":
            raise ValueError("days are only for request_changes")
        return self
