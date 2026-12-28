"""T-105 check: saved preferences round-trip (PREF-02, PREF-04, §11.1, §12.2).

An in-memory fake stands in for `user_preferences`; the integration test repeats the
round trip and the one-document-per-user rule against MongoDB.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.db import Document
from app.modules.auth.tokens import Role, create_access_token
from app.modules.users.preferences_repository import get_preferences_repo

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("p" * 64))
NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
URL = "/api/v1/users/me/preferences"
ALICE, BOB = "a" * 24, "b" * 24

FULL: dict[str, Any] = {
    "styles": ["cultural", "foodie"],
    "interests": ["history", "food", "art"],
    "budget_band": "moderate",
    "stay_tier": "mid_range",
    "transport": "public_transit",
    "pace": "relaxed",
    "access_flags": ["limited_walking"],
}
EMPTY: dict[str, Any] = {
    "styles": [],
    "interests": [],
    "budget_band": None,
    "stay_tier": None,
    "transport": None,
    "pace": None,
    "access_flags": [],
}


class FakePrefs:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    async def get(self, *, user_id: str) -> Document | None:
        doc = self.docs.get(user_id)
        return dict(doc) if doc else None

    async def put(self, *, user_id: str, values: dict[str, Any], now: datetime) -> None:
        self.docs[user_id] = {**values, "saved_at": now}

    async def delete(self, *, user_id: str) -> int:
        return 1 if self.docs.pop(user_id, None) else 0


@pytest.fixture
def prefs() -> FakePrefs:
    return FakePrefs()


@pytest.fixture
def client(app: FastAPI, prefs: FakePrefs) -> TestClient:
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_preferences_repo] = lambda: prefs
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    return TestClient(app)


def auth(user_id: str = ALICE, role: Role = "user") -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role=role, settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def test_saved_preferences_come_back_as_saved(client: TestClient) -> None:
    saved = client.put(URL, json=FULL, headers=auth())
    assert saved.status_code == 200
    assert saved.json() == {**FULL, "saved_at": "2026-12-24T09:00:00Z"}

    read = client.get(URL, headers=auth())
    assert read.status_code == 200
    assert read.json() == saved.json()


def test_nothing_saved_reads_as_empty(client: TestClient) -> None:
    assert client.get(URL, headers=auth()).json() == {**EMPTY, "saved_at": None}


def test_saving_replaces_every_field(client: TestClient) -> None:
    client.put(URL, json=FULL, headers=auth())
    client.put(URL, json={"pace": "packed"}, headers=auth())

    assert client.get(URL, headers=auth()).json() == {
        **EMPTY,
        "pace": "packed",
        "saved_at": "2026-12-24T09:00:00Z",
    }


def test_each_user_sees_only_their_own(client: TestClient) -> None:
    client.put(URL, json=FULL, headers=auth(ALICE))
    assert client.get(URL, headers=auth(BOB)).json()["saved_at"] is None


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"interests": ["food", "food"]}, "body.interests"),
        (
            {"interests": ["history", "culture", "art", "food", "nature", "shopping"]},
            "body.interests",
        ),
        ({"styles": ["luxury"]}, "body.styles.0"),
        ({"budget_band": "unlimited"}, "body.budget_band"),
        ({"access_flags": ["needs a wheelchair"]}, "body.access_flags.0"),
        ({"name": "Asha"}, "body.name"),
    ],
)
def test_bad_choices_are_refused_by_field(
    client: TestClient, prefs: FakePrefs, body: dict[str, Any], field: str
) -> None:
    response = client.put(URL, json=body, headers=auth())

    assert response.status_code == 422
    assert field in {".".join(f["loc"]) for f in response.json()["error"]["details"]["fields"]}
    assert prefs.docs == {}


def test_the_demo_cannot_save_preferences(client: TestClient, prefs: FakePrefs) -> None:
    """§16.2: the demo account is read-only."""
    response = client.put(URL, json=FULL, headers=auth(role="demo"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert prefs.docs == {}
    assert client.get(URL, headers=auth(role="demo")).status_code == 200
