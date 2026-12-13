"""HTTP routes for destinations (§12.2), mounted under /api/v1. Thin: parse, call, respond."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.integrations.geocoding import MAX_QUERY_LENGTH, MAX_RESULTS, GeocoderDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations import service
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.destinations.schemas import DestinationSearchResponse

router = APIRouter(prefix="/destinations", tags=["destinations"])


@router.get("/search")
async def search_destinations(
    _user: CurrentUserDep,
    geocoder: GeocoderDep,
    repo: DestinationRepoDep,
    q: Annotated[str, Query(max_length=MAX_QUERY_LENGTH, description="What the user typed")],
    limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 5,
) -> DestinationSearchResponse:
    """Autocomplete with coverage tier (DATA-01, TRIP-03, TRIP-08).

    Queries under 2 characters return no items without calling the geocoder.
    503 `geocoding_unavailable` when Photon fails and nothing is cached.
    """
    return await service.search(geocoder, repo, q, limit)
