"""Where a value came from: `SourceRef` (blueprint §8.2, DATA-09).

Every factual value the user sees is stored as {value, source}. This is the
shape of `source`. T-112 adds the provenance validators (reject `llm_estimate`,
require `reason` when unavailable) on top of this model.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SourceType = Literal[
    "osm",
    "wikidata",
    "wikipedia",
    "wikimedia_commons",
    "cost_index",
    "curated",
    "api_live",
    "derived",
    "user_input",
    "llm_generated",
    "llm_estimate",  # reserved; rejected everywhere in V1 (validators in T-112)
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
    reason: str | None = None  # required when status is "unavailable" (T-112)
