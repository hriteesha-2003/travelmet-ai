"""T-109: trip model, validation and create/read (TRIP-01, TRIP-02, TRIP-03, AUTH-04).

"Validation test per rule": each rule below has its own failing case, checked for
a 422 `validation_error` that names the field. Listing, grouping and paging run
against real MongoDB in tests/integration/test_trips_mongodb.py.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.db import Document
from app.integrations.places import PlacesResult, get_places
from app.integrations.timezones import get_time_zones
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import Role, create_access_token
from app.modules.destinations.repository import CuratedArea, get_destination_repo
from app.modules.jobs.repository import get_job_repo
from app.modules.trips.repository import PageKey, get_trip_repo
from app.modules.trips.service import add_months, decode_cursor, encode_cursor
from tests.unit.job_fakes import FakeJobs

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("t" * 64))
ALICE, BOB = str(ObjectId()), str(ObjectId())
# 20:00 UTC on 16 Dec is already 17 Dec (01:30) in Kolkata, still 16 Dec in New York.
NOW = datetime(2026, 12, 16, 20, 0, tzinfo=UTC)
URL = "/api/v1/trips"


def valid_body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "destination": {
            "name": "Jaipur",
            "region": "Rajasthan",
            "country": "India",
            "country_code": "in",
            "lat": 26.9155,
            "lon": 75.819,
            "osm_id": "R1950062",
            # What a search result also carries; the server ignores and recomputes these.
            "coverage": {"tier": "curated"},
            "time_zone": {"value": "Europe/London"},
        },
        "origin": "Kolkata",
        "start_date": "2027-01-10",
        "days": 3,
        "travellers": 2,
        "budget": {"amount_minor": 2_500_000, "currency": "INR"},
        "style": "cultural",
        "interests": ["history", "food"],
        "pace": "balanced",
        "stay_tier": "mid_range",
        "transport": "mixed",
        "notes": "  Vegetarian food please.  ",
    }
    body.update(over)
    return body


class FakeTrips:
    def __init__(self) -> None:
        self.docs: dict[ObjectId, Document] = {}

    async def insert(self, doc: Document) -> str:
        doc_id = ObjectId()
        self.docs[doc_id] = {**doc, "_id": doc_id}
        return str(doc_id)

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        if not ObjectId.is_valid(trip_id):
            return None
        doc = self.docs.get(ObjectId(trip_id))
        return doc if doc and doc["user_id"] == user_id else None

    async def list(self, *, user_id: str, **_: Any) -> list[Document]:
        """Every trip of the user, unpaged: paging is tested against MongoDB."""
        return [d for d in self.docs.values() if d["user_id"] == user_id]


class FakeTimeZones:
    async def at(self, *, lat: float, lon: float) -> str | None:
        if lat >= 80:  # stands in for a point with no time zone
            return None
        return "America/New_York" if lon < 0 else "Asia/Kolkata"


class FakeDestinations:
    def __init__(self, areas: list[CuratedArea]) -> None:
        self.areas = areas

    async def curated_areas(self) -> list[CuratedArea]:
        return self.areas


class FakePlaces:
    """Saving a trip only reads the places cache; it must never query Overpass."""

    def __init__(self, cached: PlacesResult | None) -> None:
        self._cached = cached

    async def cached(self, lat: float, lon: float, **_: Any) -> PlacesResult | None:
        return self._cached

    async def around(self, *_: Any, **__: Any) -> None:
        raise AssertionError("trip creation must not wait for Overpass")


def places_with(attractions: int, food: int) -> PlacesResult:
    return PlacesResult.model_validate(
        {
            "lat": 0,
            "lon": 0,
            "radius_m": 10_000,
            "places": [],
            "counts": {"attraction": attractions, "food": food, "stay": 0},
            "retrieved_at": "2026-12-16T08:00:00Z",
        }
    )


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return UserRecord(
            id=user_id, name="A", email="a@example.com", password_hash="x", created_at=NOW
        )


@pytest.fixture
def trips() -> FakeTrips:
    return FakeTrips()


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def client(app: FastAPI, trips: FakeTrips, jobs: FakeJobs) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_trip_repo] = lambda: trips
    app.dependency_overrides[get_job_repo] = lambda: jobs
    app.dependency_overrides[get_time_zones] = lambda: FakeTimeZones()
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations([])
    app.dependency_overrides[get_places] = lambda: FakePlaces(None)
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    yield TestClient(app)


def auth(user_id: str = ALICE, role: Role = "user") -> dict[str, str]:
    # Tokens are checked against the real clock, not the fixed one the trip rules use.
    token = create_access_token(
        user_id=user_id, role=role, settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def field_errors(response: Any) -> dict[str, str]:
    """{"body.days": "type", ...} from a 422 envelope."""
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    return {".".join(f["loc"]): f["type"] for f in error["details"]["fields"]}


# --- create: the happy path ---------------------------------------------------------


def test_create_returns_a_draft_with_server_derived_tz_and_tier(
    client: TestClient, trips: FakeTrips
) -> None:
    response = client.post(URL, json=valid_body(), headers=auth())

    assert response.status_code == 201, response.text
    trip = response.json()
    assert trip["status"] == "draft"
    assert trip["group"] == "upcoming"
    assert (trip["start_date"], trip["end_date"], trip["days"]) == ("2027-01-10", "2027-01-12", 3)
    dest = trip["destination"]
    # The client's "curated" and "Europe/London" are ignored (TRIP-03).
    assert (dest["tz"], dest["tier"], dest["slug"]) == ("Asia/Kolkata", "unchecked", None)
    assert dest["country_code"] == "IN"
    assert dest["source"]["url"] == "https://www.openstreetmap.org/relation/1950062"
    assert dest["source"]["attribution"] == "© OpenStreetMap contributors"
    assert trip["budget"] == {"amount_minor": 2_500_000, "currency": "INR"}
    assert trip["notes"] == "Vegetarian food please."
    assert trip["out_of_date"] is False
    assert trip["current_version_id"] is None
    stored = next(iter(trips.docs.values()))
    assert stored["user_id"] == ALICE
    assert "coverage" not in stored["destination"]


def test_create_marks_a_curated_destination(app: FastAPI, client: TestClient) -> None:
    area = CuratedArea(slug="jaipur", country_code="IN", lat=26.9124, lon=75.7873, radius_km=10)
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations([area])

    dest = client.post(URL, json=valid_body(), headers=auth()).json()["destination"]

    assert (dest["tier"], dest["slug"]) == ("curated", "jaipur")


def test_blank_optional_text_is_stored_as_none(client: TestClient) -> None:
    trip = client.post(URL, json=valid_body(origin="  ", notes=""), headers=auth()).json()

    assert (trip["origin"], trip["notes"]) == (None, None)


@pytest.mark.parametrize(("days", "end"), [(1, "2027-01-10"), (7, "2027-01-16")])
def test_duration_bounds_are_accepted(client: TestClient, days: int, end: str) -> None:
    trip = client.post(URL, json=valid_body(days=days), headers=auth()).json()

    assert trip["end_date"] == end


def test_create_requires_sign_in(client: TestClient, trips: FakeTrips) -> None:
    assert client.post(URL, json=valid_body()).status_code == 401
    assert trips.docs == {}


# --- create: one test per validation rule (TRIP-01, TRIP-02) -------------------------


@pytest.mark.parametrize(
    ("over", "field", "kind"),
    [
        # Duration 1–7 days (P0)
        ({"days": 0}, "body.days", "greater_than_equal"),
        ({"days": 8}, "body.days", "less_than_equal"),
        # Travellers 1–10
        ({"travellers": 0}, "body.travellers", "greater_than_equal"),
        ({"travellers": 11}, "body.travellers", "less_than_equal"),
        # Budget: positive, whole minor units, a supported currency
        (
            {"budget": {"amount_minor": 0, "currency": "INR"}},
            "body.budget.amount_minor",
            "greater_than",
        ),
        (
            {"budget": {"amount_minor": 10.5, "currency": "INR"}},
            "body.budget.amount_minor",
            "int_from_float",
        ),
        (
            {"budget": {"amount_minor": 10**13, "currency": "INR"}},
            "body.budget.amount_minor",
            "less_than_equal",
        ),
        (
            {"budget": {"amount_minor": 100, "currency": "XYZ"}},
            "body.budget.currency",
            "literal_error",
        ),
        (
            {"budget": {"amount_minor": 100, "currency": "inr"}},  # codes are upper case
            "body.budget.currency",
            "literal_error",
        ),
        # Choices come from fixed lists
        ({"style": "luxury"}, "body.style", "literal_error"),
        ({"pace": "slow"}, "body.pace", "literal_error"),
        ({"stay_tier": "hostel"}, "body.stay_tier", "literal_error"),
        ({"transport": "helicopter"}, "body.transport", "literal_error"),
        # Interests: 1–5, known, no repeats
        ({"interests": []}, "body.interests", "too_short"),
        (
            {"interests": ["history", "food", "art", "nature", "shopping", "nightlife"]},
            "body.interests",
            "too_long",
        ),
        ({"interests": ["history", "surfing"]}, "body.interests.1", "literal_error"),
        ({"interests": ["food", "food"]}, "body.interests", "value_error"),
        # Notes ≤ 500 characters; origin ≤ 100
        ({"notes": "x" * 501}, "body.notes", "string_too_long"),
        ({"origin": "x" * 101}, "body.origin", "string_too_long"),
        # Start date must be a real date
        ({"start_date": "2027-02-30"}, "body.start_date", "date_from_datetime_parsing"),
        # No unknown fields
        ({"budget_band": "tight"}, "body.budget_band", "extra_forbidden"),
    ],
)
def test_rule(
    client: TestClient, trips: FakeTrips, over: dict[str, Any], field: str, kind: str
) -> None:
    response = client.post(URL, json=valid_body(**over), headers=auth())

    assert field_errors(response) == {field: kind}
    assert trips.docs == {}


@pytest.mark.parametrize(
    ("change", "field", "kind"),
    [
        ({"name": "   "}, "body.destination.name", "string_too_short"),
        ({"country_code": "IND"}, "body.destination.country_code", "string_pattern_mismatch"),
        ({"lat": 91}, "body.destination.lat", "less_than_equal"),
        ({"lon": -181}, "body.destination.lon", "greater_than_equal"),
    ],
)
def test_destination_rule(
    client: TestClient, change: dict[str, Any], field: str, kind: str
) -> None:
    body = valid_body()
    body["destination"] = {**body["destination"], **change}

    assert field_errors(client.post(URL, json=body, headers=auth())) == {field: kind}


def test_destination_must_be_given(client: TestClient) -> None:
    body = valid_body()
    del body["destination"]

    assert field_errors(client.post(URL, json=body, headers=auth())) == {
        "body.destination": "missing"
    }


def test_destination_without_a_time_zone_is_rejected(client: TestClient) -> None:
    body = valid_body()
    body["destination"] = {**body["destination"], "lat": 80.0}  # FakeTimeZones: no zone

    errors = field_errors(client.post(URL, json=body, headers=auth()))

    assert errors == {"body.destination": "destination_unresolved"}


def test_start_date_before_today_at_the_destination_is_rejected(client: TestClient) -> None:
    # It is already 17 Dec in Kolkata, so 16 Dec has passed there.
    errors = field_errors(
        client.post(URL, json=valid_body(start_date="2026-12-16"), headers=auth())
    )

    assert errors == {"body.start_date": "date_in_past"}
    ok = client.post(URL, json=valid_body(start_date="2026-12-17"), headers=auth())
    assert ok.status_code == 201


def test_today_follows_the_destination_time_zone(client: TestClient) -> None:
    # Still 16 Dec in New York, so 16 Dec is "today" there and allowed.
    body = valid_body(start_date="2026-12-16")
    body["destination"] = {**body["destination"], "lat": 40.7, "lon": -74.0, "country_code": "US"}

    assert client.post(URL, json=body, headers=auth()).status_code == 201


def test_start_date_more_than_18_months_ahead_is_rejected(client: TestClient) -> None:
    # Today in Kolkata is 17 Dec 2026, so the last allowed day is 17 Jun 2028.
    assert (
        client.post(URL, json=valid_body(start_date="2028-06-17"), headers=auth()).status_code
        == 201
    )
    errors = field_errors(
        client.post(URL, json=valid_body(start_date="2028-06-18"), headers=auth())
    )

    assert errors == {"body.start_date": "date_too_far"}


def test_errors_never_echo_the_users_input(client: TestClient) -> None:
    response = client.post(
        URL, json=valid_body(notes="call me on 9876543210" + "x" * 500), headers=auth()
    )

    assert "9876543210" not in response.text


# --- read: ownership -------------------------------------------------------------------


def test_owner_can_read_their_trip(client: TestClient) -> None:
    trip_id = client.post(URL, json=valid_body(), headers=auth()).json()["id"]

    response = client.get(f"{URL}/{trip_id}", headers=auth())

    assert response.status_code == 200
    assert response.json()["destination"]["name"] == "Jaipur"


def add_job(jobs: FakeJobs, trip_id: str, status: str, user_id: str = ALICE) -> str:
    doc = {"user_id": user_id, "trip_id": trip_id, "type": "generate", "status": status}
    return asyncio.run(jobs.insert(doc))


def test_a_trip_being_planned_names_its_job(client: TestClient, jobs: FakeJobs) -> None:
    """§13.4: the dashboard follows a planning trip's job (T-126)."""
    planning = client.post(URL, json=valid_body(), headers=auth()).json()["id"]
    idle = client.post(URL, json=valid_body(), headers=auth()).json()["id"]
    add_job(jobs, idle, "failed")
    running = add_job(jobs, planning, "running")

    assert client.get(f"{URL}/{planning}", headers=auth()).json()["active_job_id"] == running
    assert client.get(f"{URL}/{idle}", headers=auth()).json()["active_job_id"] is None
    listed = client.get(URL, params={"group": "upcoming"}, headers=auth()).json()["items"]
    assert {t["id"]: t["active_job_id"] for t in listed} == {planning: running, idle: None}


@pytest.mark.parametrize("who", ["someone else", "malformed id", "unknown id"])
def test_other_users_missing_and_malformed_trips_are_all_404(client: TestClient, who: str) -> None:
    trip_id = client.post(URL, json=valid_body(), headers=auth()).json()["id"]
    path, headers = {
        "someone else": (trip_id, auth(BOB)),
        "malformed id": ("not-an-id", auth()),
        "unknown id": (str(ObjectId()), auth()),
    }[who]

    response = client.get(f"{URL}/{path}", headers=headers)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "trip_not_found"


# --- helpers ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2026, 12, 17), 18, date(2028, 6, 17)),
        (date(2026, 8, 31), 18, date(2028, 2, 29)),  # leap year, clamped
        (date(2027, 8, 31), 18, date(2029, 2, 28)),
        (date(2026, 1, 15), 11, date(2026, 12, 15)),
    ],
)
def test_add_months(start: date, months: int, expected: date) -> None:
    assert add_months(start, months) == expected


def test_cursor_round_trip_and_garbage(client: TestClient) -> None:
    key = PageKey(start_date="2027-01-10", trip_id=str(ObjectId()))
    assert decode_cursor(encode_cursor(key)) == key

    for bad in ("garbage!", "e30", encode_cursor(PageKey("2027-13-01", key.trip_id))):
        response = client.get(f"{URL}?cursor={bad}", headers=auth())
        assert field_errors(response) == {"query.cursor": "invalid_cursor"}


def test_the_demo_reads_its_trips_but_cannot_create_one(
    client: TestClient, trips: FakeTrips
) -> None:
    """T-131, §16.2: the demo account is read-only."""
    response = client.post("/api/v1/trips", json=valid_body(), headers=auth(role="demo"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert trips.docs == {}
    assert client.get("/api/v1/trips", headers=auth(role="demo")).status_code == 200


def test_list_rejects_unknown_groups_and_limits(client: TestClient) -> None:
    assert field_errors(client.get(f"{URL}?group=drafts", headers=auth())) == {
        "query.group": "literal_error"
    }
    assert field_errors(client.get(f"{URL}?limit=51", headers=auth())) == {
        "query.limit": "less_than_equal"
    }


@pytest.mark.parametrize(
    ("cached", "tier"),
    [(places_with(64, 120), "map_only"), (places_with(3, 1), "insufficient"), (None, "unchecked")],
    ids=["map-only", "insufficient-still-saves", "nothing-cached"],
)
def test_create_stores_the_tier_from_cached_counts(
    app: FastAPI, client: TestClient, cached: PlacesResult | None, tier: str
) -> None:
    """T-134: an Insufficient trip can be saved; generation is what gets refused."""
    app.dependency_overrides[get_places] = lambda: FakePlaces(cached)
    response = client.post("/api/v1/trips", json=valid_body(), headers=auth())
    assert response.status_code == 201
    assert response.json()["destination"]["tier"] == tier
