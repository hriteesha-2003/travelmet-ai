"""Response shapes for /destinations (§12.2). Generated into the web app's types."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.provenance import SourceRef
from app.integrations.geocoding import Place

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
