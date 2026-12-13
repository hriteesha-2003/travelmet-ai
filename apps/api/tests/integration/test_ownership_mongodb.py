"""T-103 against a real MongoDB: ownership filters never return another user's data."""

import asyncio
import uuid

import pytest
from bson import ObjectId

from app.core.config import Settings
from app.core.db import make_client
from app.core.ownership import owned_filter, owner_filter

pytestmark = pytest.mark.integration


async def check_filters() -> None:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    try:
        collection = client[settings.mongodb_db]["notes"]
        alice, bob = str(ObjectId()), str(ObjectId())
        alice_note, bob_note = ObjectId(), ObjectId()
        await collection.insert_many(
            [{"_id": alice_note, "user_id": alice}, {"_id": bob_note, "user_id": bob}]
        )

        own = owned_filter(user_id=alice, resource_id=str(alice_note))
        foreign = owned_filter(user_id=alice, resource_id=str(bob_note))
        assert own is not None and foreign is not None

        assert await collection.find_one(own) is not None
        assert await collection.find_one(foreign) is None
        listed = await collection.find(owner_filter(user_id=alice)).to_list()
        assert [d["_id"] for d in listed] == [alice_note]
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_owned_and_owner_filters() -> None:
    asyncio.run(check_filters())
