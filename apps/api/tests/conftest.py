"""Shared test fixtures. pytest loads this file automatically (like a Jest setup file)."""

from typing import Any

import pytest
from fastapi import FastAPI
from pymongo.errors import ServerSelectionTimeoutError

from app.core.config import Settings
from app.core.db import get_db
from app.core.errors import AppError
from app.main import create_app

# The developer's own .env (a real TAVILY_API_KEY, say) must not change what tests do.
Settings.model_config["env_file"] = None


class FakeDb:
    """Stands in for MongoDB in unit tests. Only what the code under test calls."""

    def __init__(self, reachable: bool = True) -> None:
        self.reachable = reachable

    async def command(self, name: str) -> dict[str, Any]:
        if not self.reachable:
            raise ServerSelectionTimeoutError("no servers available")
        return {"ok": 1}


@pytest.fixture
def fake_db() -> FakeDb:
    return FakeDb()


@pytest.fixture
def app(fake_db: FakeDb) -> FastAPI:
    """A fresh app on a fake database, with test-only routes that force each kind of error.

    Unit tests use TestClient without `with`, so the startup hook (which connects to
    MongoDB) does not run; get_db is overridden to return the fake instead.
    """
    app = create_app(Settings(app_env="test", log_level="INFO"))
    app.dependency_overrides[get_db] = lambda: fake_db

    @app.get("/_test/boom")
    async def boom() -> None:
        raise RuntimeError("database password is hunter2")  # must never reach the client

    @app.get("/_test/app-error")
    async def app_error() -> None:
        raise AppError(404, "trip_not_found", "Trip not found.", details={"hint": "check the id"})

    @app.get("/_test/items/{item_id}")
    async def item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    return app
