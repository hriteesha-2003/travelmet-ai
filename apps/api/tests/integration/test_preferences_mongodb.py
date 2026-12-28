"""T-105 against real MongoDB: the round trip, and one document per user."""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.modules.users import preferences_repository
from app.modules.users.preferences_repository import PreferencesRepository

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


async def exercise(db: Database) -> None:
    await ensure_indexes(db, {preferences_repository.COLLECTION: preferences_repository.INDEXES})
    repo = PreferencesRepository(db)
    await repo.put(user_id="alice", values={"pace": "relaxed", "styles": ["foodie"]}, now=NOW)
    await repo.put(user_id="alice", values={"pace": "packed", "styles": []}, now=NOW)
    await repo.put(user_id="bob", values={"pace": "balanced", "styles": []}, now=NOW)

    alice = await repo.get(user_id="alice")
    assert alice is not None
    assert (alice["pace"], alice["styles"]) == ("packed", [])
    assert alice["saved_at"].replace(tzinfo=UTC) == NOW
    collection = db[preferences_repository.COLLECTION]
    assert await collection.count_documents({"user_id": "alice"}) == 1
    assert await repo.delete(user_id="alice") == 1
    assert await repo.get(user_id="alice") is None
    assert await repo.get(user_id="bob") is not None


def test_preferences_round_trip_and_stay_one_per_user() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
