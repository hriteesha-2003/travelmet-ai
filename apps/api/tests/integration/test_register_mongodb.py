"""T-101 against a real MongoDB: the unique index enforces one account per email.

Needs MongoDB at MONGODB_URL (default mongodb://localhost:27017). Skip with
pytest -m "not integration". Uses a throwaway database, dropped afterwards.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.db import Database
from app.main import create_app
from app.modules.auth.passwords import verify_password

pytestmark = pytest.mark.integration

VALID = {"name": "Asha Rao", "email": "asha@example.com", "password": "correct horse battery"}


def run(client: TestClient, fn: Callable[[], Awaitable[Any]]) -> Any:
    assert client.portal is not None, "use TestClient inside `with`"
    return client.portal.call(fn)


@pytest.fixture
def live() -> Iterator[tuple[TestClient, Database]]:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    app = create_app(settings)  # the real index registry, including users.email_unique
    with TestClient(app) as client:
        db: Database = app.state.db
        yield client, db
        run(client, lambda: db.client.drop_database(settings.mongodb_db))


def test_register_stores_a_verifiable_argon2id_hash(live: tuple[TestClient, Database]) -> None:
    client, db = live

    response = client.post("/api/v1/auth/register", json=VALID)

    assert response.status_code == 201
    stored = run(client, lambda: db.users.find_one({"email": "asha@example.com"}))
    assert stored is not None
    assert str(stored["_id"]) == response.json()["id"]
    assert stored["password_hash"].startswith("$argon2id$")
    assert stored["password_hash"] != VALID["password"]
    assert verify_password(stored["password_hash"], VALID["password"])


def test_duplicate_email_in_any_case_returns_409(live: tuple[TestClient, Database]) -> None:
    client, db = live
    assert client.post("/api/v1/auth/register", json=VALID).status_code == 201

    response = client.post("/api/v1/auth/register", json={**VALID, "email": "Asha@EXAMPLE.com"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"
    assert run(client, lambda: db.users.count_documents({})) == 1


def test_users_email_index_is_unique(live: tuple[TestClient, Database]) -> None:
    client, db = live

    info = run(client, db.users.index_information)

    assert info["email_unique"]["unique"] is True
