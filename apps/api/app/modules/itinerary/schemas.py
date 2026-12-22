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


class Day(_Strict):
    day: int = Field(ge=1, le=MAX_DAYS)
    date: date
    title: Prose
    weather: Fact[Weather]
    notes: list[Fact[str] | Prose] = Field(default_factory=list)
    slots: list[Activity]


class Fx(_Strict):
    """The rate used to convert local prices to the trip currency, with its date (DATA-06)."""

    from_: Currency = Field(alias="from")
    to: Currency
    rate: Decimal | None = Field(default=None, gt=0)
    source: SourceRef

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _rate_matches_source(self) -> Self:
        check_value_matches_source(self.rate, self.source)
        return self


class Budget(_Strict):
    """Totals, all `derived` in Python. Unknown lines are counted, never guessed (§8.5)."""

    typical_minor: Minor
    low_minor: Minor
    high_minor: Minor
    currency: Currency
    per_person_minor: Minor
    remaining_minor: int  # negative when over budget
    utilisation: float = Field(ge=0)  # typical / trip budget; above 1 means over
    unknown_items: int = Field(ge=0)
    by_category: dict[str, Minor] = Field(default_factory=dict)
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


class ItineraryVersion(_Strict):
    trip_id: str
    user_id: str
    version: int = Field(ge=1)
    status: VersionStatus
    created_from: CreatedFrom = "generation"
    created_at: datetime | None = None
    fx: Fx | None = None  # absent when no conversion was needed
    days: list[Day] = Field(min_length=1, max_length=MAX_DAYS)
    budget: Budget
    issues: list[Issue] = Field(default_factory=list)
    generation: Generation | None = None  # absent for edits and restores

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
        if self.fx and self.fx.to != self.budget.currency:
            raise ValueError("the fx rate must convert into the budget currency")
        if self.status == "needs_review" and not any(i.severity == "critical" for i in self.issues):
            raise ValueError("needs_review means a critical issue is still open")
        if self.status == "proposed" and any(i.severity == "critical" for i in self.issues):
            raise ValueError("a critical issue blocks 'proposed' (§10.4)")
        return self
