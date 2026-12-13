"""The adapter cache against a real MongoDB: round trip, expiry, overwrite, TTL index."""

import asyncio
import uuid
from datetime import timedelta

import pytest

from app.core.config import Settings
from app.core.db import ensure_indexes, make_client
from app.integrations import cache
from app.integrations.cache import MongoCache, cache_key

pytestmark = pytest.mark.integration


async def exercise_cache() -> None:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    db = client[settings.mongodb_db]
    try:
        await ensure_indexes(db, {cache.COLLECTION: cache.INDEXES})
        store = MongoCache(db)
        key = cache_key("photon", {"q": "kolkata"})

        assert await store.get(key) is None
        await store.set(key, provider="photon", value=[{"name": "Kolkata"}], ttl=timedelta(days=30))
        assert await store.get(key) == [{"name": "Kolkata"}]

        await store.set(key, provider="photon", value=[], ttl=timedelta(days=30))
        assert await store.get(key) == []  # overwritten, not duplicated
        assert await db[cache.COLLECTION].count_documents({}) == 1

        await store.set(key, provider="photon", value=["old"], ttl=timedelta(seconds=-1))
        assert await store.get(key) is None  # expired entries are misses before the sweep

        indexes = await db[cache.COLLECTION].index_information()
        assert indexes["expires_at_ttl"]["expireAfterSeconds"] == 0
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_mongo_cache() -> None:
    asyncio.run(exercise_cache())


def test_cache_keys_are_stable_and_distinct() -> None:
    a = cache_key("photon", {"q": "kolkata", "limit": 5})
    assert a == cache_key("photon", {"limit": 5, "q": "kolkata"})  # key order doesn't matter
    assert a != cache_key("photon", {"q": "kolkata", "limit": 6})
    assert a != cache_key("overpass", {"q": "kolkata", "limit": 5})
