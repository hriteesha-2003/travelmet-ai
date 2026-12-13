"""T-004 check: write and read against a real MongoDB, with indexes created at startup.

Needs MongoDB at MONGODB_URL (default mongodb://localhost:27017):
    docker compose up -d mongodb
Each test uses its own throwaway database, dropped afterwards.
Skip with:  pytest -m "not integration"
"""

import uuid
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo import ASCENDING, IndexModel

from app.core.config import Settings
from app.core.db import Database
from app.main import create_app

pytestmark = pytest.mark.integration

TEST_INDEXES = {
    "notes": [IndexModel([("user_id", ASCENDING), ("created_at", ASCENDING)], name="user_created")]
}


def run(client: TestClient, fn: Callable[[], Awaitable[Any]]) -> Any:
    """Run async code on the app's event loop, where the Mongo client lives."""
    assert client.portal is not None, "use TestClient inside `with`"
    return client.portal.call(fn)


@pytest.fixture
def live_app() -> Iterator[tuple[TestClient, Database]]:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    app: FastAPI = create_app(settings, indexes=TEST_INDEXES)
    # `with` runs the startup hook: connect to MongoDB and create TEST_INDEXES.
    with TestClient(app) as client:
        db: Database = app.state.db
        yield client, db
        run(client, lambda: db.client.drop_database(settings.mongodb_db))


def test_write_then_read_a_document(live_app: tuple[TestClient, Database]) -> None:
    client, db = live_app

    async def round_trip() -> dict[str, Any] | None:
        inserted = await db.notes.insert_one({"user_id": "u1", "text": "hello"})
        return await db.notes.find_one({"_id": inserted.inserted_id, "user_id": "u1"})

    found = run(client, round_trip)

    assert found is not None
    assert found["text"] == "hello"


def test_registered_indexes_exist_after_startup(live_app: tuple[TestClient, Database]) -> None:
    client, db = live_app

    info = run(client, db.notes.index_information)

    assert "user_created" in info


def test_health_reports_database_ok(live_app: tuple[TestClient, Database]) -> None:
    client, _ = live_app

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
