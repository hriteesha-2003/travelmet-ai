"""Response shapes for /destinations (§12.2). Generated into the web app's types."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.provenance import Fact, SourceRef
from app.integrations.geocoding import Place
from app.modules.itinerary.schemas import Description, Photo
from app.modules.trips.options import Currency, StayTier

# §8.7. "unchecked": not a curated destination, and the OSM place counts for the
# Map-only / Insufficient split could not be read yet (T-134). Never guessed.
CoverageTier = Literal["curated", "map_only", "insufficient", "unchecked"]


class PlaceCounts(BaseModel):
    """OpenStreetMap places found within the destination's search radius (§8.7)."""

    attractions: int
    food: int
    radius_m: int
    retrieved_at: datetime = Field(description="When Overpass returned these places")
    source: SourceRef


class Coverage(BaseModel):
    tier: CoverageTier
    curated_slug: str | None = Field(
        default=None, description="The curated dataset this place matched, when tier is curated"
    )
    web_prices: bool = Field(
        default=False,
        description="No curated prices, but estimates are searched for on the web (ADR 0078)",
    )
    counts: PlaceCounts | None = Field(
        default=None, description="Map-only / Insufficient: the counts the tier came from"
    )


class SupportedDestination(BaseModel):
    slug: str
    name: str
    country: str | None


class DestinationSuggestion(Place):
    coverage: Coverage


class DestinationSearchResponse(BaseModel):
    items: list[DestinationSuggestion]


class BandAmounts(BaseModel):
    """Each budget band as an amount: the band × the cheapest plan, rounded up to a whole
    unit of the currency. Minor units."""

    tight: Fact[int]
    moderate: Fact[int]
    generous: Fact[int]


class CheapestPlan(BaseModel):
    """The cheapest plan a curated destination allows at a stay tier (§19.1, PREF-03):
    stay and food, with the 10% buffer, from its cost index, and each budget band as an
    amount. The trip form suggests the saved band's. A suggestion, never a price."""

    slug: str
    days: int
    travellers: int
    stay_tier: StayTier
    currency: Currency
    amount_minor: Fact[int] = Field(
        description="In `currency`'s minor units; unavailable when the dataset has no price"
    )
    by_band: BandAmounts = Field(
        description="Each band × `amount_minor`; unavailable when `amount_minor` is"
    )


class TodaysWeather(BaseModel):
    """The day's forecast at the destination, in its own calendar (ADR 0073)."""

    date: date
    t_max_c: float | None
    t_min_c: float | None
    rain_prob: int | None
    summary: str | None
    source: SourceRef  # Open-Meteo, forecast


class FeaturedDestination(BaseModel):
    """A curated destination on the landing page (DISC-02, ADR 0073). Each part says
    where it came from; a part that couldn't be fetched is null, never made up."""

    slug: str
    name: str
    country: str | None
    description: Description | None  # Wikipedia's summary, cut at a sentence end
    photo: Photo | None  # the city's Commons image, with author and licence
    weather: TodaysWeather | None
