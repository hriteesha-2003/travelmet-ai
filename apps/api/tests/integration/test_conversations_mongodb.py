"""T-301 against real MongoDB: one chat per trip and user, capped, and expiring."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.modules.assistant import repository
from app.modules.assistant.repository import ConversationRepository
from app.modules.assistant.schemas import MAX_MESSAGES

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 2, 9, 0, tzinfo=UTC)


def message(n: int) -> dict[str, object]:
    return {"id": f"m{n}", "role": "user", "text": f"#{n}", "created_at": NOW}


async def exercise(db: Database) -> None:
    await ensure_indexes(db, {repository.COLLECTION: repository.INDEXES})
    repo = ConversationRepository(db)
    await repo.append(user_id="alice", trip_id="t1", messages=[message(0)], now=NOW)
    await repo.append(user_id="bob", trip_id="t1", messages=[message(1)], now=NOW)
    await repo.append(user_id="alice", trip_id="t2", messages=[message(2)], now=NOW)

    alice_t1 = await repo.get(user_id="alice", trip_id="t1")
    assert alice_t1 is not None and [m["text"] for m in alice_t1["messages"]] == ["#0"]
    bob_t1 = await repo.get(user_id="bob", trip_id="t1")
    assert bob_t1 is not None and [m["text"] for m in bob_t1["messages"]] == ["#1"]
    assert await repo.get(user_id="bob", trip_id="t2") is None

    # Capped: the newest MAX_MESSAGES stay, oldest first.
    more = [message(n) for n in range(3, 3 + MAX_MESSAGES + 5)]
    later = NOW + timedelta(minutes=5)
    await repo.append(user_id="alice", trip_id="t1", messages=more, now=later)
    capped = await repo.get(user_id="alice", trip_id="t1")
    assert capped is not None and len(capped["messages"]) == MAX_MESSAGES
    assert capped["messages"][-1]["text"] == more[-1]["text"]
    assert capped["updated_at"].replace(tzinfo=UTC) == later
    collection = db[repository.COLLECTION]
    assert await collection.count_documents({"user_id": "alice", "trip_id": "t1"}) == 1

    ttl = (await collection.index_information())["inactive_ttl"]
    assert ttl["expireAfterSeconds"] == 180 * 24 * 3600

    # T-303: a question no worker will answer is taken back out, and only that one.
    await repo.remove(user_id="alice", trip_id="t2", message_id="m2")
    await repo.remove(user_id="bob", trip_id="t1", message_id="m0")  # not Bob's: no change
    emptied = await repo.get(user_id="alice", trip_id="t2")
    assert emptied is not None and emptied["messages"] == []
    still = await repo.get(user_id="bob", trip_id="t1")
    assert still is not None and [m["id"] for m in still["messages"]] == ["m1"]

    # T-304: a proposal is marked applied once, in its own message, for its owner only.
    proposal = {"id": "p1", "status": "proposed", "applied_version_id": None}
    offer = {**message(9), "role": "assistant", "proposal": proposal}
    await repo.append(user_id="alice", trip_id="t3", messages=[message(8), offer], now=NOW)

    async def mark(user_id: str) -> bool:
        return await repo.mark_applied(
            user_id=user_id, trip_id="t3", proposal_id="p1", version_id="v2", now=NOW
        )

    assert not await mark("bob")
    assert await mark("alice")
    assert not await mark("alice")  # once
    applied = await repo.get(user_id="alice", trip_id="t3")
    assert applied is not None
    assert applied["messages"][1]["proposal"] == {
        "id": "p1", "status": "applied", "applied_version_id": "v2"
    }  # fmt: skip
    assert "proposal" not in applied["messages"][0]


def test_conversations_are_one_per_trip_and_user_and_capped() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
