"""Response shapes for /destinations (§12.2). Generated into the web app's types."""

from typing import Literal

from pydantic import BaseModel, Field

from app.integrations.geocoding import Place

# §8.7. "unchecked": not a curated destination, and the Map-only / Insufficient
# check (OSM place counts, T-134) has not run yet. Never guessed.
CoverageTier = Literal["curated", "map_only", "insufficient", "unchecked"]


class Coverage(BaseModel):
    tier: CoverageTier
    curated_slug: str | None = Field(
        default=None, description="The curated dataset this place matched, when tier is curated"
    )


class DestinationSuggestion(Place):
    coverage: Coverage


class DestinationSearchResponse(BaseModel):
    items: list[DestinationSuggestion]
