"""T-110 check, server half: "client and server reject the same bad inputs" (TRIP-02).

Every case in packages/contracts/fixtures/trip-validation.json goes through
POST /api/v1/trips here, and through the web form's rules in
apps/web/src/features/trips/rules.test.ts. Each rejected case must be reported on
the same top-level field by both; each accepted case must pass both.
"""

import copy
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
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
from app.modules.auth.tokens import create_access_token
from app.modules.destinations.repository import CuratedArea, get_destination_repo
from app.modules.trips.repository import get_trip_repo

FIXTURE = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "trip-validation.json"
CASES: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
NOW = datetime.fromisoformat(CASES["now"].replace("Z", "+00:00"))
SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("s" * 64))


def build(patch: dict[str, Any]) -> dict[str, Any]:
    """The valid body with dotted-path changes applied; None removes the field."""
    body: dict[str, Any] = copy.deepcopy(CASES["valid"])
    for path, value in patch.items():
        *parents, last = path.split(".")
        target = body
        for key in parents:
            target = target[key]
        if value is None:
            target.pop(last, None)
        else:
            target[last] = value
    return body


class Trips:
    async def insert(self, doc: Document) -> str:
        return str(ObjectId())


class TimeZones:
    """Kolkata's zone, except near the poles, where there is none (the fixture's case)."""

    async def at(self, *, lat: float, lon: float) -> str | None:
        return None if lat >= 80 else "Asia/Kolkata"


class Destinations:
    async def curated_areas(self) -> list[CuratedArea]:
        return []


class NoPlaces:
    async def cached(self, lat: float, lon: float, **_: Any) -> PlacesResult | None:
        return None


class Users:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return UserRecord(
            id=user_id, name="A", email="a@example.com", password_hash="x", created_at=NOW
        )


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: Users()
    app.dependency_overrides[get_trip_repo] = lambda: Trips()
    app.dependency_overrides[get_time_zones] = lambda: TimeZones()
    app.dependency_overrides[get_destination_repo] = lambda: Destinations()
    app.dependency_overrides[get_places] = lambda: NoPlaces()
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    token = create_access_token(
        user_id=str(ObjectId()), role="user", settings=SETTINGS, now=datetime.now(UTC)
    )
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {token}"
    yield client


@pytest.mark.parametrize("case", CASES["rejected"], ids=lambda c: c["name"])
def test_rejected_on_the_same_field(client: TestClient, case: dict[str, Any]) -> None:
    response = client.post("/api/v1/trips", json=build(case["set"]))

    assert response.status_code == 422, response.text
    fields = response.json()["error"]["details"]["fields"]
    assert {f["loc"][1] for f in fields if f["loc"][0] == "body"} == {case["field"]}


@pytest.mark.parametrize("case", CASES["accepted"], ids=lambda c: c["name"])
def test_accepted(client: TestClient, case: dict[str, Any]) -> None:
    response = client.post("/api/v1/trips", json=build(case["set"]))

    assert response.status_code == 201, response.text
