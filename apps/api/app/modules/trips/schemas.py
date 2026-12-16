"""Request and response shapes for /trips (TRIP-01, TRIP-02, §11.1, §12).

Shape rules live here and fail as a 422 `validation_error` with one entry per
field. Rules that need the destination's time zone (the start-date window) are
checked in the service and reported in the same format.
"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.provenance import SourceRef
from app.modules.destinations.schemas import CoverageTier
from app.modules.trips.options import (
    CURRENCIES,
    MAX_DAYS,
    MAX_INTERESTS,
    MAX_NOTES,
    MAX_TRAVELLERS,
    MIN_DAYS,
    MIN_TRAVELLERS,
    Interest,
    Pace,
    StayTier,
    Style,
    Transport,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
TripStatus = Literal["draft", "planning", "in_review", "approved"]  # §11.2
TripGroup = Literal["upcoming", "in_review", "past"]  # TRIP-04

# Largest budget accepted, in minor units: 10 billion major units. Stops overflow
# and typos, far above any real on-ground budget.
MAX_BUDGET_MINOR = 10**12


class DestinationInput(BaseModel):
    """The place the user picked from search (T-108).

    The client sends what Photon said; the server works out the time zone and the
    coverage tier itself, so a client cannot claim a tier it doesn't have.
    """

    model_config = ConfigDict(extra="ignore")  # the search result carries more fields

    name: ShortText
    region: str | None = Field(default=None, max_length=100)
    country: ShortText
    country_code: str = Field(pattern=r"^[A-Za-z]{2}$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    osm_id: str | None = Field(default=None, max_length=32)

    @field_validator("country_code")
    @classmethod
    def upper(cls, value: str) -> str:
        return value.upper()


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_minor: int = Field(
        gt=0, le=MAX_BUDGET_MINOR, description="On-ground budget, in minor units (paise, cents)"
    )
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")

    @field_validator("currency")
    @classmethod
    def supported_currency(cls, value: str) -> str:
        code = value.upper()
        if code not in CURRENCIES:
            raise ValueError("This currency isn't supported.")
        return code


class TripCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destination: DestinationInput
    origin: str | None = Field(default=None, max_length=100, description="Display only")
    start_date: date
    days: int = Field(ge=MIN_DAYS, le=MAX_DAYS)
    travellers: int = Field(ge=MIN_TRAVELLERS, le=MAX_TRAVELLERS)
    budget: Budget
    style: Style
    interests: list[Interest] = Field(min_length=1, max_length=MAX_INTERESTS)
    pace: Pace
    stay_tier: StayTier
    transport: Transport
    notes: str | None = Field(default=None, max_length=MAX_NOTES)

    @field_validator("origin", "notes")
    @classmethod
    def blank_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("interests")
    @classmethod
    def no_repeats(cls, value: list[Interest]) -> list[Interest]:
        if len(set(value)) != len(value):
            raise ValueError("Pick each interest once.")
        return value


class TripDestination(BaseModel):
    """§11.1 trips.destination, as stored and returned."""

    slug: str | None = Field(description="Curated dataset slug, when the tier is curated")
    name: str
    region: str | None
    country: str
    country_code: str
    lat: float
    lon: float
    osm_id: str | None
    tz: str
    tier: CoverageTier
    source: SourceRef


class Trip(BaseModel):
    id: str
    destination: TripDestination
    origin: str | None
    start_date: date
    end_date: date
    days: int
    travellers: int
    budget: Budget
    style: Style
    interests: list[Interest]
    pace: Pace
    stay_tier: StayTier
    transport: Transport
    notes: str | None
    status: TripStatus
    group: TripGroup
    current_version_id: str | None
    approved_version_id: str | None
    out_of_date: bool
    created_at: datetime
    updated_at: datetime


class TripPage(BaseModel):
    items: list[Trip]
    next_cursor: str | None
