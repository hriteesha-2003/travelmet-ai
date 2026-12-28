"""T-102 against a real MongoDB: refresh tokens, rotation, reuse and logout.

Needs MongoDB at MONGODB_URL (default mongodb://localhost:27017). Skip with
pytest -m "not integration". Uses a throwaway database, dropped afterwards.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response  # Starlette's TestClient uses httpx2 when it is installed

from app.core.config import Settings
from app.core.db import Database
from app.main import create_app
from app.modules.auth.sessions_repository import RefreshTokenRepository
from app.modules.auth.tokens import hash_refresh_token

pytestmark = pytest.mark.integration

USER = {"name": "Asha Rao", "email": "asha@example.com", "password": "correct horse battery"}
CSRF = {"X-Travelmet-CSRF": "1", "Origin": "http://localhost:5173"}


def run(client: TestClient, fn: Callable[[], Awaitable[Any]]) -> Any:
    assert client.portal is not None, "use TestClient inside `with`"
    return client.portal.call(fn)


@pytest.fixture
def live() -> Iterator[tuple[TestClient, Database]]:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    app = create_app(settings)
    with TestClient(app, base_url="https://testserver") as client:
        db: Database = app.state.db
        assert client.post("/api/v1/auth/register", json=USER).status_code == 201
        yield client, db
        run(client, lambda: db.client.drop_database(settings.mongodb_db))


def login(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/login", json={"email": USER["email"], "password": USER["password"]}
    )
    assert response.status_code == 200
    token: str | None = response.cookies.get("tm_refresh")
    assert token
    return token


def post(client: TestClient, path: str, token: str) -> Response:
    client.cookies.clear()
    response: Response = client.post(path, headers={**CSRF, "Cookie": f"tm_refresh={token}"})
    return response


def test_refresh_tokens_indexes_include_ttl_on_expires_at(
    live: tuple[TestClient, Database],
) -> None:
    client, db = live
    indexes = run(client, lambda: db.refresh_tokens.index_information())

    assert indexes["token_hash_unique"]["unique"] is True
    assert indexes["expires_at_ttl"]["expireAfterSeconds"] == 0
    assert {"user_id", "family_id"} <= set(indexes)


def test_stored_document_matches_the_spec_and_holds_no_raw_token(
    live: tuple[TestClient, Database],
) -> None:
    client, db = live
    raw = login(client)

    doc = run(client, lambda: db.refresh_tokens.find_one({}))

    assert set(doc) == {
        "_id",
        "user_id",
        "family_id",
        "token_hash",
        "created_at",
        "expires_at",
        "rotated_at",
        "revoked",
    }
    assert doc["token_hash"] == hash_refresh_token(raw)
    assert raw not in str(doc)
    lifetime = doc["expires_at"] - doc["created_at"]
    assert lifetime.days == 7


def test_rotation_then_reuse_revokes_the_family_then_logout(
    live: tuple[TestClient, Database],
) -> None:
    client, db = live
    first = login(client)
    rotated = post(client, "/api/v1/auth/refresh", first)
    assert rotated.status_code == 200
    second = rotated.cookies.get("tm_refresh")
    assert second and second != first

    assert post(client, "/api/v1/auth/refresh", first).status_code == 401  # reuse
    docs = run(client, lambda: db.refresh_tokens.find({}).to_list())
    assert len(docs) == 2
    assert all(d["revoked"] for d in docs)
    assert post(client, "/api/v1/auth/refresh", second).status_code == 401

    third = login(client)  # a fresh sign-in starts a new family
    assert post(client, "/api/v1/auth/logout", third).status_code == 204
    assert post(client, "/api/v1/auth/refresh", third).status_code == 401


def test_mark_rotated_is_compare_and_set(live: tuple[TestClient, Database]) -> None:
    client, db = live
    repo = RefreshTokenRepository(db)
    token_hash = hash_refresh_token(login(client))
    now = datetime.now(UTC)

    first = run(client, lambda: repo.mark_rotated(token_hash, now))
    second = run(client, lambda: repo.mark_rotated(token_hash, now))

    assert (first, second) == (True, False)
