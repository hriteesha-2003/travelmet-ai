"""T-134 check: coverage tiers and the Map-only / Insufficient flows (TRIP-08, §8.7).

E16–E18-style fixtures: a Map-only Indian city (Varanasi-like), a Map-only city abroad
(Lisbon-like), and a village with too little map data (Insufficient). The places
adapter is a fake returning hand-made counts; the adapter is tested in test_places.py.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_app_settings
from app.core.errors import AppError
from app.core.provenance import SourceRef
from app.integrations.base import Unavailable
from app.integrations.places import Place, PlacesResult, get_places
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import create_access_token
from app.modules.destinations.coverage import (
    MIN_ATTRACTIONS,
    MIN_FOOD,
    RULES,
    assess,
    ensure_can_generate,
    supported,
    tier_from_counts,
)
from app.modules.destinations.repository import CuratedArea, get_destination_repo

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("c" * 64))
NOW = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
OSM = SourceRef(type="osm", name="OpenStreetMap", status="verified")

VARANASI = (25.3176, 82.9739, "IN")
LISBON = (38.7223, -9.1393, "PT")
VILLAGE = (30.9045, 79.2350, "IN")
JAIPUR_AREA = CuratedArea(slug="jaipur", country_code="IN", lat=26.9124, lon=75.7873, radius_km=10)


def result(attractions: int, food: int, stays: int = 5) -> PlacesResult:
    places: list[Place] = []
    for category, n in (("attraction", attractions), ("food", food), ("stay", stays)):
        for i in range(n):
            places.append(
                Place(
                    id=f"osm:node/{len(places) + 1}",
                    name=f"{category} {i}",
                    category=category,  # type: ignore[arg-type]
                    kind="museum" if category == "attraction" else "restaurant",
                    lat=0,
                    lon=0,
                    tags={},
                    source=OSM,
                )
            )
    return PlacesResult(
        lat=0,
        lon=0,
        radius_m=10_000,
        places=places,
        counts={"attraction": attractions, "food": food, "stay": stays},
        retrieved_at=NOW,
    )


E16 = result(attractions=64, food=120)  # Varanasi-like: dense old city
E17 = result(attractions=210, food=480)  # Lisbon-like
E18 = result(attractions=3, food=1, stays=2)  # a small village


class FakePlaces:
    """`cached` answers from `cache`; `around` from `live` (and records the call)."""

    def __init__(
        self,
        live: PlacesResult | Unavailable | None = None,
        cache: PlacesResult | None = None,
    ) -> None:
        self.live = live
        self.cache = cache
        self.around_calls = 0

    async def around(self, lat: float, lon: float, **_: Any) -> PlacesResult | Unavailable:
        self.around_calls += 1
        assert self.live is not None, "Overpass should not be asked"
        return self.live

    async def cached(self, lat: float, lon: float, **_: Any) -> PlacesResult | None:
        return self.cache


class FakeDestinations:
    def __init__(self, areas: list[CuratedArea], names: list[tuple[str, str, str | None]]) -> None:
        self.areas, self.names = areas, names

    async def curated_areas(self) -> list[CuratedArea]:
        return self.areas

    async def curated_names(self) -> list[tuple[str, str, str | None]]:
        return self.names


def run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


# --- Tiers from counts (E16–E18) ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("where", "places", "tier"),
    [(VARANASI, E16, "map_only"), (LISBON, E17, "map_only"), (VILLAGE, E18, "insufficient")],
    ids=["E16-varanasi", "E17-lisbon", "E18-village"],
)
def test_fixtures_produce_the_right_tier(
    where: tuple[float, float, str], places: PlacesResult, tier: str
) -> None:
    coverage = run(assess(*where, [JAIPUR_AREA], FakePlaces(live=places), fetch=True))  # type: ignore[arg-type]
    assert coverage.tier == tier
    assert coverage.counts is not None
    assert (coverage.counts.attractions, coverage.counts.food) == (
        places.counts["attraction"],
        places.counts["food"],
    )
    assert coverage.counts.source.type == "osm" and coverage.counts.retrieved_at == NOW
    assert coverage.counts.radius_m == 10_000


@pytest.mark.parametrize(
    ("attractions", "food", "tier"),
    [
        (15, 15, "map_only"),
        (15, 14, "insufficient"),
        (14, 15, "insufficient"),
        (0, 0, "insufficient"),
    ],
)
def test_minimums_are_15_attractions_and_15_food_places(
    attractions: int, food: int, tier: str
) -> None:
    assert (MIN_ATTRACTIONS, MIN_FOOD) == (15, 15)
    assert tier_from_counts(attractions, food) == tier


def test_a_curated_place_needs_no_overpass_query() -> None:
    places = FakePlaces()
    coverage = run(assess(26.92, 75.80, "IN", [JAIPUR_AREA], places, fetch=True))  # type: ignore[arg-type]
    assert (coverage.tier, coverage.curated_slug, places.around_calls) == ("curated", "jaipur", 0)


def test_overpass_unavailable_is_unchecked_not_a_guess() -> None:
    down = FakePlaces(live=Unavailable("overpass", "places_unavailable", "busy"))
    coverage = run(assess(*VARANASI, [], down, fetch=True))  # type: ignore[arg-type]
    assert coverage.tier == "unchecked" and coverage.counts is None


def test_cache_only_never_queries_overpass() -> None:
    cold = FakePlaces()
    assert run(assess(*VARANASI, [], cold, fetch=False)).tier == "unchecked"  # type: ignore[arg-type]
    warm = FakePlaces(cache=E16)
    assert run(assess(*VARANASI, [], warm, fetch=False)).tier == "map_only"  # type: ignore[arg-type]
    assert cold.around_calls == warm.around_calls == 0


# --- What each tier allows (behaviour) ------------------------------------------------------------


def test_what_each_tier_allows() -> None:
    assert (RULES["curated"].can_generate, RULES["curated"].costs_available) == (True, True)
    # Map-only: a plan, but prices unavailable ("cannot estimate").
    assert (RULES["map_only"].can_generate, RULES["map_only"].costs_available) == (True, False)
    # Insufficient: saved, never planned.
    assert (RULES["insufficient"].can_generate, RULES["insufficient"].costs_available) == (
        False,
        False,
    )
    # Unchecked: generation re-checks the counts in its research step.
    assert (RULES["unchecked"].can_generate, RULES["unchecked"].costs_available) == (True, False)


def test_insufficient_is_refused_with_an_explanation_and_supported_destinations() -> None:
    repo = FakeDestinations(
        [], [("jaipur", "Jaipur", "India"), ("singapore", "Singapore", "Singapore")]
    )
    names = run(supported(repo))  # type: ignore[arg-type]
    with pytest.raises(AppError) as caught:
        ensure_can_generate("insufficient", names)
    error = caught.value
    assert (error.status_code, error.code) == (409, "coverage_insufficient")
    assert "enough map data" in error.message
    assert "Jaipur, Singapore" in error.message
    assert [d["slug"] for d in error.details["supported"]] == ["jaipur", "singapore"]


@pytest.mark.parametrize("tier", ["curated", "map_only", "unchecked"])
def test_other_tiers_may_generate(tier: str) -> None:
    ensure_can_generate(tier, [])  # type: ignore[arg-type]


def test_refusal_reads_well_before_any_destination_is_curated() -> None:
    with pytest.raises(AppError) as caught:
        ensure_can_generate("insufficient", [])
    assert caught.value.message.endswith("plan a trip yet.")


# --- GET /api/v1/destinations/coverage -----------------------------------------------------------


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return UserRecord(
            id=user_id, name="Alice", email="alice@example.com", password_hash="x", created_at=NOW
        )


def client_with(
    app: FastAPI, places: FakePlaces, areas: list[CuratedArea] | None = None
) -> TestClient:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_places] = lambda: places
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations(areas or [], [])
    return TestClient(app)


def auth() -> dict[str, str]:
    token = create_access_token(
        user_id=str(ObjectId()), role="user", settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def test_endpoint_returns_tier_and_counts(app: FastAPI) -> None:
    places = FakePlaces(live=E16)
    response = client_with(app, places).get(
        "/api/v1/destinations/coverage?lat=25.3176&lon=82.9739&country_code=in", headers=auth()
    )
    assert response.status_code == 200
    body = response.json()
    assert body["tier"] == "map_only"
    assert (body["counts"]["attractions"], body["counts"]["food"]) == (64, 120)
    assert body["counts"]["source"]["type"] == "osm"
    assert places.around_calls == 1


def test_endpoint_says_curated_for_a_curated_area(app: FastAPI) -> None:
    response = client_with(app, FakePlaces(), [JAIPUR_AREA]).get(
        "/api/v1/destinations/coverage?lat=26.92&lon=75.8&country_code=IN", headers=auth()
    )
    assert response.json() == {
        "tier": "curated",
        "curated_slug": "jaipur",
        "web_prices": False,
        "counts": None,
    }


def test_endpoint_needs_sign_in_and_valid_coordinates(app: FastAPI) -> None:
    client = client_with(app, FakePlaces(live=E16))
    assert client.get("/api/v1/destinations/coverage?lat=25&lon=82").status_code == 401
    for query in ("lat=91&lon=0", "lat=0&lon=181", "lat=0", "lat=0&lon=0&country_code=IND"):
        response = client.get(f"/api/v1/destinations/coverage?{query}", headers=auth())
        assert response.status_code == 422, query
