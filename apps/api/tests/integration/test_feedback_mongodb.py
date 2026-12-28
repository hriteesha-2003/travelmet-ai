"""T-306 against real MongoDB: one rating per user per target, replaced when rated
again (also when two arrive at once), listed newest first and only to their owner."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.modules.feedback import repository
from app.modules.feedback.repository import FeedbackRepository

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)
STOP = {"type": "activity", "id": "act_01", "version_id": "v1"}
PLAN = {"type": "itinerary", "id": "v1"}
REPLY = {"type": "assistant_reply", "id": "m2", "trip_id": "t1"}


def rating(target: dict[str, Any], value: str, reason: str | None = None) -> dict[str, Any]:
    return {"target": target, "trip_id": "t1", "rating": value, "reason": reason, "place": None}


async def exercise(db: Database) -> None:
    await ensure_indexes(db, {repository.COLLECTION: repository.INDEXES})
    repo = FeedbackRepository(db)
    collection = db[repository.COLLECTION]

    first = await repo.rate(user_id="alice", fields=rating(STOP, "up", "my_interest"), now=NOW)
    later = NOW + timedelta(minutes=5)
    again = await repo.rate(user_id="alice", fields=rating(STOP, "down"), now=later)
    assert again["id"] == first["id"]
    assert (again["rating"], again["reason"]) == ("down", None)
    assert again["created_at"].replace(tzinfo=UTC) == NOW
    assert again["updated_at"].replace(tzinfo=UTC) == later
    assert "user_id" not in again and "key" not in again
    assert await collection.count_documents({"user_id": "alice"}) == 1

    # The same stop id in another version is another target.
    await repo.rate(user_id="alice", fields=rating({**STOP, "version_id": "v2"}, "up"), now=NOW)
    # Two of the same rating at once: still one document, no error.
    await asyncio.gather(
        *(repo.rate(user_id="alice", fields=rating(REPLY, "up", "helpful"), now=later)
          for _ in range(5))
    )  # fmt: skip
    replies = {"user_id": "alice", "target.type": "assistant_reply"}
    assert await collection.count_documents(replies) == 1

    await repo.rate(user_id="bob", fields=rating(PLAN, "up"), now=later + timedelta(minutes=1))
    newest = later + timedelta(minutes=2)
    await repo.rate(user_id="alice", fields=rating(PLAN, "down", "too_rushed"), now=newest)

    listed = await repo.find(user_id="alice", trip_id=None, target_type=None, limit=50)
    assert [r["target"]["type"] for r in listed][0] == "itinerary"
    assert len(listed) == 4 and all(r["updated_at"] for r in listed)
    stops = await repo.find(user_id="alice", trip_id="t1", target_type="activity", limit=50)
    assert sorted(r["target"]["version_id"] for r in stops) == ["v1", "v2"]
    assert await repo.find(user_id="alice", trip_id="t9", target_type=None, limit=50) == []
    assert len(await repo.find(user_id="alice", trip_id=None, target_type=None, limit=2)) == 2
    bobs = await repo.find(user_id="bob", trip_id=None, target_type=None, limit=50)
    assert [r["rating"] for r in bobs] == ["up"]

    names = set(await collection.index_information())
    assert {"user_target_type", "user_target", "user_trip"} <= names

    # T-308: clearing what was learned deletes only the user's stop ratings.
    assert await repo.delete_for(user_id="bob", target_type="activity") == 0
    assert await repo.delete_for(user_id="alice", target_type="activity") == 2
    left = await repo.find(user_id="alice", trip_id=None, target_type=None, limit=50)
    assert sorted(r["target"]["type"] for r in left) == ["assistant_reply", "itinerary"]
    assert len(await repo.find(user_id="bob", trip_id=None, target_type=None, limit=50)) == 1


def test_ratings_are_one_per_target_and_owner() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
