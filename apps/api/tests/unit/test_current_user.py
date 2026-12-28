"""T-103: current_user, GET /auth/me, and the ownership pattern (AUTH-04).

Trips arrive in T-109; until then a test-only "note" resource follows exactly the
pattern trips will use, so the check "another user's resource → 404" is covered.
"""

from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_app_settings
from app.core.db import Document
from app.core.ownership import not_found, owned_filter, owner_filter
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import create_access_token

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("c" * 64))
ALICE = str(ObjectId())
BOB = str(ObjectId())
ALICE_NOTE = str(ObjectId())
BOB_NOTE = str(ObjectId())
NOTES: list[Document] = [
    {"_id": ObjectId(ALICE_NOTE), "user_id": ALICE, "text": "alice's"},
    {"_id": ObjectId(BOB_NOTE), "user_id": BOB, "text": "bob's"},
]


def matches(doc: Document, query: Document) -> bool:
    return all(doc.get(k) == v for k, v in query.items())


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        if user_id != ALICE:
            return None
        return UserRecord(
            id=ALICE,
            name="Alice",
            email="alice@example.com",
            password_hash="$argon2id$not-used",
            created_at=datetime(2026, 12, 1, tzinfo=UTC),
        )


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()

    # Test-only routes shaped like the real trip routes will be.
    @app.get("/_test/notes/{note_id}")
    async def get_note(note_id: str, user: CurrentUserDep) -> dict[str, str]:
        query = owned_filter(user_id=user.id, resource_id=note_id)
        doc = next((n for n in NOTES if query and matches(n, query)), None)
        if doc is None:
            raise not_found("note")
        return {"text": doc["text"]}

    @app.get("/_test/notes")
    async def list_notes(user: CurrentUserDep) -> list[str]:
        query = owner_filter(user_id=user.id)
        return [n["text"] for n in NOTES if matches(n, query)]

    return TestClient(app)


def bearer(
    user_id: str = ALICE, *, issued: datetime | None = None, key: str | None = None
) -> dict[str, str]:
    settings = SETTINGS if key is None else Settings(app_env="test", jwt_secret=SecretStr(key))
    token = create_access_token(
        user_id=user_id, role="user", settings=settings, now=issued or datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


# --- GET /auth/me ----------------------------------------------------------------------


def test_me_returns_the_signed_in_user(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers=bearer())

    assert response.status_code == 200
    assert response.json() == {
        "id": ALICE,
        "name": "Alice",
        "email": "alice@example.com",
        "created_at": "2026-12-01T00:00:00Z",
        "role": "user",
    }


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Basic YWxpY2U6c2VjcmV0"},
        bearer(issued=datetime.now(UTC) - timedelta(minutes=16)),
        bearer(key="z" * 64),
    ],
    ids=["no-header", "garbage", "basic-auth", "expired", "wrong-key"],
)
def test_me_without_a_valid_access_token_is_401(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/auth/me", headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "auth_required"
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_for_a_deleted_account_is_401(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers=bearer(str(ObjectId())))

    assert response.status_code == 401


# --- ownership pattern -----------------------------------------------------------------


def test_owner_can_read_their_resource(client: TestClient) -> None:
    response = client.get(f"/_test/notes/{ALICE_NOTE}", headers=bearer(ALICE))

    assert response.status_code == 200
    assert response.json() == {"text": "alice's"}


def test_another_users_resource_is_404_not_403(client: TestClient) -> None:
    response = client.get(f"/_test/notes/{BOB_NOTE}", headers=bearer(ALICE))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "note_not_found"


def test_missing_and_foreign_resources_look_identical(client: TestClient) -> None:
    foreign = client.get(f"/_test/notes/{BOB_NOTE}", headers=bearer(ALICE)).json()["error"]
    missing = client.get(f"/_test/notes/{ObjectId()}", headers=bearer(ALICE)).json()["error"]
    malformed = client.get("/_test/notes/not-an-id", headers=bearer(ALICE)).json()["error"]

    for error in (foreign, missing, malformed):
        assert (error["code"], error["message"]) == (
            "note_not_found",
            "This note could not be found.",
        )


def test_lists_contain_only_the_callers_resources(client: TestClient) -> None:
    assert client.get("/_test/notes", headers=bearer(ALICE)).json() == ["alice's"]
    assert client.get("/_test/notes", headers=bearer(BOB)).json() == ["bob's"]


def test_protected_routes_reject_anonymous_callers(client: TestClient) -> None:
    assert client.get(f"/_test/notes/{ALICE_NOTE}").status_code == 401


def test_owned_filter_never_matches_by_id_alone() -> None:
    query = owned_filter(user_id=ALICE, resource_id=ALICE_NOTE)

    assert query == {"_id": ObjectId(ALICE_NOTE), "user_id": ALICE}
    assert owned_filter(user_id="", resource_id=ALICE_NOTE) is None
    assert owned_filter(user_id=ALICE, resource_id="nope") is None
    with pytest.raises(ValueError):
        owner_filter(user_id="")
