"""T-108: GET /api/v1/destinations/search, with coverage tiers (DATA-01, TRIP-03, TRIP-08).

The geocoder and the curated-destination repository are fakes; the geocoder itself
is tested in test_geocoding.py. Places below are hand-made, not real Photon output.
"""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2 when it is installed
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.errors import DependencyDown
from app.core.provenance import SourceRef
from app.core.rate_limit import Decision, MemoryRateLimiter, RateLimiter, get_rate_limiter
from app.integrations.base import Unavailable
from app.integrations.geocoding import Place, TimeZone, get_geocoder
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import create_access_token
from app.modules.destinations.repository import CuratedArea, FeaturedArea, get_destination_repo
from app.modules.destinations.service import coverage_for, distance_km

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("d" * 64))
USER_ID = str(ObjectId())
NOW = datetime(2026, 12, 13, tzinfo=UTC)
PHOTON = SourceRef(type="api_live", name="Photon", status="verified", retrieved_at=NOW)


def place(name: str, lat: float, lon: float, country_code: str = "IN") -> Place:
    return Place(
        name=name,
        region="Rajasthan",
        country="India",
        country_code=country_code,
        lat=lat,
        lon=lon,
        kind="city",
        osm_id="R1",
        time_zone=TimeZone(
            value="Asia/Kolkata",
            source=SourceRef(type="derived", name="timezonefinder", status="verified"),
        ),
        source=PHOTON,
    )


JAIPUR = place("Jaipur", 26.9155, 75.8190)
JAIPA = place("Jaipa", 24.0210, 82.5405)
JAIPUR_AREA = CuratedArea(slug="jaipur", country_code="IN", lat=26.9124, lon=75.7873, radius_km=10)


class FakeGeocoder:
    def __init__(self, result: list[Place] | Unavailable) -> None:
        self.result = result
        self.calls: list[tuple[str, int]] = []

    async def search(self, query: str, *, limit: int = 5) -> list[Place] | Unavailable:
        self.calls.append((query, limit))
        return self.result


class FakeRepo:
    def __init__(self, areas: list[CuratedArea]) -> None:
        self.areas = areas

    async def curated_areas(self) -> list[CuratedArea]:
        return self.areas

    async def curated_names(self) -> list[tuple[str, str, str | None]]:
        return [(a.slug, a.slug.title(), "India") for a in self.areas]

    async def featured(self) -> list[FeaturedArea]:
        return [
            FeaturedArea(
                a.slug, a.slug.title(), "India", a.lat, a.lon, "Asia/Kolkata", None, a.country_code
            )
            for a in self.areas
        ]


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return UserRecord(
            id=user_id,
            name="Alice",
            email="alice@example.com",
            password_hash="$argon2id$not-used",
            created_at=NOW,
        )


class Clock:
    """A clock the test moves."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class DownLimiter:
    async def hit(self, key: str, *, limit: int, window_s: int, now: datetime) -> Decision:
        raise DependencyDown("rate limit store unreachable")

    async def release(self, key: str, token: str) -> None:
        pass


def make_client(
    app: FastAPI,
    geocoder: FakeGeocoder,
    areas: list[CuratedArea] | None = None,
    *,
    limiter: RateLimiter | None = None,
    clock: Clock | None = None,
    settings: Settings = SETTINGS,
) -> TestClient:
    app.state.settings = settings
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_geocoder] = lambda: geocoder
    app.dependency_overrides[get_destination_repo] = lambda: FakeRepo(areas or [])
    shared = limiter or MemoryRateLimiter()
    app.dependency_overrides[get_rate_limiter] = lambda: shared
    app.dependency_overrides[get_clock] = lambda: clock or Clock()
    return TestClient(app)


def auth(user_id: str = USER_ID, settings: Settings = SETTINGS) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role="user", settings=settings, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def test_search_returns_name_coordinates_time_zone_and_tier(app: FastAPI) -> None:
    geocoder = FakeGeocoder([JAIPUR, JAIPA])
    client = make_client(app, geocoder, [JAIPUR_AREA])

    response = client.get("/api/v1/destinations/search?q=jaip", headers=auth())

    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["name"] for i in items] == ["Jaipur", "Jaipa"]
    first = items[0]
    assert (first["lat"], first["lon"]) == (26.9155, 75.819)
    assert first["time_zone"]["value"] == "Asia/Kolkata"
    assert first["source"]["name"] == "Photon"
    assert first["coverage"] == {
        "tier": "curated",
        "curated_slug": "jaipur",
        "web_prices": False,
        "counts": None,
    }
    assert items[1]["coverage"] == {
        "tier": "unchecked",
        "curated_slug": None,
        "web_prices": False,
        "counts": None,
    }
    assert geocoder.calls == [("jaip", 5)]


def test_no_curated_datasets_means_nothing_is_curated(app: FastAPI) -> None:
    client = make_client(app, FakeGeocoder([JAIPUR]))

    items = client.get("/api/v1/destinations/search?q=jaipur", headers=auth()).json()["items"]

    assert items[0]["coverage"]["tier"] == "unchecked"


def test_limit_is_passed_and_bounded(app: FastAPI) -> None:
    geocoder = FakeGeocoder([])
    client = make_client(app, geocoder)

    assert client.get("/api/v1/destinations/search?q=ko&limit=8", headers=auth()).json() == {
        "items": []
    }
    assert geocoder.calls == [("ko", 8)]
    for bad in ("0", "11"):
        response = client.get(f"/api/v1/destinations/search?q=ko&limit={bad}", headers=auth())
        assert response.status_code == 422


def test_overlong_query_is_rejected(app: FastAPI) -> None:
    client = make_client(app, FakeGeocoder([]))

    response = client.get(f"/api/v1/destinations/search?q={'a' * 101}", headers=auth())

    assert response.status_code == 422


def test_geocoder_down_is_503_with_stable_code(app: FastAPI) -> None:
    down = Unavailable("photon", "geocoding_unavailable", "Photon did not answer")
    client = make_client(app, FakeGeocoder(down))

    response = client.get("/api/v1/destinations/search?q=jaipur", headers=auth())

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "geocoding_unavailable"
    assert "Photon" not in error["message"]  # the provider's detail stays in the logs


def test_with_the_geocoder_down_curated_cities_are_still_found_by_name(app: FastAPI) -> None:
    """Photon refused Render's shared address: the launch cities stay searchable."""
    down = Unavailable("photon", "geocoding_unavailable", "Photon did not answer")
    client = make_client(app, FakeGeocoder(down), [JAIPUR_AREA])

    response = client.get("/api/v1/destinations/search?q=Jai", headers=auth())

    assert response.status_code == 200
    (jaipur,) = response.json()["items"]
    assert (jaipur["name"], jaipur["lat"], jaipur["lon"]) == ("Jaipur", 26.9124, 75.7873)
    assert jaipur["time_zone"]["value"] == "Asia/Kolkata"
    assert jaipur["source"]["type"] == "curated"
    assert jaipur["coverage"]["tier"] == "curated"
    # Nothing curated by that name: still the honest 503.
    pur = client.get("/api/v1/destinations/search?q=pur", headers=auth())
    assert pur.json()["items"][0]["name"] == "Jaipur"  # anywhere in the name
    other = client.get("/api/v1/destinations/search?q=kashmir", headers=auth())
    assert other.status_code == 503
    assert other.json()["error"]["message"].endswith("you can still pick one of: Jaipur.")


def test_supported_destinations_are_the_curated_ones(app: FastAPI) -> None:
    """T-133: what an Insufficient trip suggests instead (§8.7)."""
    client = make_client(app, FakeGeocoder([]), areas=[JAIPUR_AREA])

    response = client.get("/api/v1/destinations/supported", headers=auth())

    assert response.status_code == 200
    assert response.json() == [{"slug": "jaipur", "name": "Jaipur", "country": "India"}]
    assert client.get("/api/v1/destinations/supported").status_code == 401


def test_requires_sign_in(app: FastAPI) -> None:
    geocoder = FakeGeocoder([JAIPUR])
    client = make_client(app, geocoder)

    response = client.get("/api/v1/destinations/search?q=jaipur")

    assert response.status_code == 401
    assert geocoder.calls == []


def test_lookalike_results_are_merged_keeping_the_first(app: FastAPI) -> None:
    county = place("Jaipur", 26.9784, 75.7122)  # same name, region and country
    other_state = place("Jaipur", 23.4732, 86.1364).model_copy(update={"region": "West Bengal"})
    client = make_client(app, FakeGeocoder([JAIPUR, county, other_state]))

    items = client.get("/api/v1/destinations/search?q=jaipur", headers=auth()).json()["items"]

    assert [(i["region"], i["lat"]) for i in items] == [
        ("Rajasthan", 26.9155),
        ("West Bengal", 23.4732),
    ]


# --- the autocomplete limit (§16.3, T-404) ------------------------------------------


def search(
    client: TestClient, q: str = "jaipur", headers: dict[str, str] | None = None
) -> Response:
    response: Response = client.get(f"/api/v1/destinations/search?q={q}", headers=headers or auth())
    return response


def test_the_61st_search_in_a_minute_is_429_with_retry_after(app: FastAPI) -> None:
    geocoder = FakeGeocoder([JAIPUR])
    clock = Clock()
    client = make_client(app, geocoder, clock=clock)

    search(client)  # the oldest of the 60, at NOW
    clock.now = NOW + timedelta(seconds=20)
    assert all(search(client).status_code == 200 for _ in range(59))

    refused = search(client)

    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "40"  # when the first search leaves the window
    error = refused.json()["error"]
    assert error["code"] == "rate_limited"
    assert error["message"] == "Too many searches. You can search again in 40 seconds."
    assert error["details"] == {"retry_after_s": 40}
    assert len(geocoder.calls) == 60  # the refused search never reached Photon

    clock.now = NOW + timedelta(seconds=60, milliseconds=1)
    assert search(client).status_code == 200  # one slot freed


def test_the_limit_is_per_user(app: FastAPI) -> None:
    settings = Settings(app_env="test", jwt_secret=SecretStr("d" * 64), autocomplete_limit=2)
    client = make_client(app, FakeGeocoder([JAIPUR]), settings=settings)
    alice, bob = auth(settings=settings), auth(str(ObjectId()), settings=settings)

    assert [search(client, headers=alice).status_code for _ in range(3)] == [200, 200, 429]
    assert search(client, headers=bob).status_code == 200


def test_the_limit_and_window_come_from_settings(app: FastAPI) -> None:
    settings = Settings(
        app_env="test",
        jwt_secret=SecretStr("d" * 64),
        autocomplete_limit=1,
        autocomplete_window_s=5,
    )
    client = make_client(app, FakeGeocoder([JAIPUR]), settings=settings)
    headers = auth(settings=settings)

    assert search(client, headers=headers).status_code == 200
    refused = search(client, headers=headers)
    assert refused.status_code == 429 and refused.headers["Retry-After"] == "5"
    assert refused.json()["error"]["message"].endswith("in 5 seconds.")


def test_searches_go_on_when_the_limit_store_is_down(
    app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    geocoder = FakeGeocoder([JAIPUR])
    client = make_client(app, geocoder, limiter=DownLimiter())

    response = search(client)

    assert response.status_code == 200 and geocoder.calls == [("jaipur", 5)]
    assert "autocomplete_limit_unchecked" in caplog.text


def test_defaults_match_the_blueprint() -> None:
    """§16.3: autocomplete 60 per user per minute; generation 5 per user per hour (PLAT-06)."""
    settings = Settings(app_env="test")
    assert (settings.autocomplete_limit, settings.autocomplete_window_s) == (60, 60)
    assert (settings.generation_limit, settings.generation_window_s) == (5, 3600)


# --- coverage_for -------------------------------------------------------------------


def test_distance_km_matches_a_known_pair() -> None:
    # Kolkata to Jaipur is about 1,350 km in a straight line.
    assert distance_km(22.5726, 88.3639, 26.9124, 75.7873) == pytest.approx(1350, rel=0.02)


def test_place_outside_the_radius_is_not_curated() -> None:
    near = place("Amer", 26.9855, 75.8513)  # ~10.3 km from the centre
    assert coverage_for(near, [JAIPUR_AREA]).tier == "unchecked"
    inside = place("Jaipur", 26.95, 75.80)
    assert coverage_for(inside, [JAIPUR_AREA]).curated_slug == "jaipur"


def test_same_coordinates_in_another_country_is_not_curated() -> None:
    elsewhere = place("Jaipur", 26.9155, 75.8190, country_code="NP")
    assert coverage_for(elsewhere, [JAIPUR_AREA]).tier == "unchecked"


def test_nearest_curated_area_wins() -> None:
    wide = CuratedArea(slug="rajasthan", country_code="IN", lat=26.0, lon=75.0, radius_km=500)
    assert coverage_for(JAIPUR, [wide, JAIPUR_AREA]).curated_slug == "jaipur"
