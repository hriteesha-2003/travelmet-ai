"""Where a value came from: `SourceRef` (blueprint §8.2, DATA-09).

Every factual value the user sees is stored as {value, source}. This is the
shape of `source`. The validators (T-112) make dishonest data unrepresentable:

- `llm_estimate` is rejected everywhere; no field may hold a number the model made up.
- `unavailable` always carries a `reason`, and the type and status agree.
- `Sourced.value` is empty exactly when its source is unavailable.
- `Fact` (names, prices, distances, weather) never comes from the LLM; `Prose` (why
  lines, day titles) may be `llm_generated`, or a template line (`derived`/`curated`).
"""

from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SourceType = Literal[
    "osm",
    "wikidata",
    "wikipedia",
    "wikimedia_commons",
    "cost_index",
    "curated",
    "api_live",
    "web",  # ADR 0078: an amount written on a web page, checked against its text in code
    "derived",
    "user_input",
    "llm_generated",
    "llm_estimate",  # reserved; rejected everywhere in V1 (SourceRef validator below)
    "unavailable",
]
SourceStatus = Literal["verified", "estimated", "forecast", "historical", "unavailable"]
Confidence = Literal["high", "medium", "low"]


class SourceRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    type: SourceType
    name: str
    url: str | None = None
    retrieved_at: datetime | None = None
    reviewed_at: date | None = None
    status: SourceStatus
    confidence: Confidence | None = None
    licence: str | None = None
    attribution: str | None = None
    inputs: list["SourceRef"] = Field(default_factory=list)
    reason: str | None = None  # required when status is "unavailable"

    @model_validator(mode="after")
    def _honest(self) -> Self:
        if self.type == "llm_estimate":
            raise ValueError("llm_estimate is not allowed in V1: the model may not invent values")
        unavailable = self.status == "unavailable"
        if unavailable and not (self.reason and self.reason.strip()):
            raise ValueError("an unavailable source needs a reason, e.g. 'no_fee_data'")
        if unavailable != (self.type == "unavailable"):
            raise ValueError("type 'unavailable' and status 'unavailable' go together")
        return self


def unavailable(name: str, reason: str) -> SourceRef:
    """The source for a value we could not get. Pair it with `value=None`."""
    return SourceRef(type="unavailable", name=name, status="unavailable", reason=reason)


class Sourced[T](BaseModel):
    """A value and where it came from: `{value, source}` (DATA-09, ITIN-11).

    `value` is None exactly when the source is unavailable, so a missing number can
    never be shown as if it were known, and a known number always has a real source.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: T | None
    source: SourceRef

    @model_validator(mode="after")
    def _value_matches_source(self) -> Self:
        check_value_matches_source(self.value, self.source)
        return self


class Fact[T](Sourced[T]):
    """A checkable fact: a name, price, distance, duration or weather value.

    The LLM may choose and order places but never supplies these (§10.3), so a fact
    cannot have an `llm_generated` source.
    """

    @model_validator(mode="after")
    def _not_from_the_model(self) -> Self:
        if self.source.type == "llm_generated":
            raise ValueError("a factual value cannot be llm_generated; it must come from data")
        return self


class Prose(Sourced[str]):
    """Words written for the user: a day title or a "why" line.

    Written by the model (`llm_generated`) or, when the critic replaces a line that
    broke the rules, by a template (`derived` or `curated`). Never unavailable.
    """

    @model_validator(mode="after")
    def _writer(self) -> Self:
        if self.source.type not in ("llm_generated", "derived", "curated"):
            raise ValueError("prose must be llm_generated, or a derived/curated template line")
        return self


def check_value_matches_source(value: object, source: SourceRef) -> None:
    """Shared rule for anything shaped like {value, source}: empty iff unavailable."""
    if source.status == "unavailable" and value is not None:
        raise ValueError("an unavailable value must be null")
    if source.status != "unavailable" and value is None:
        raise ValueError("a null value must say why: use an unavailable source with a reason")
