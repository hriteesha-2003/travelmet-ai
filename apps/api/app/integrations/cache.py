"""Adapter response cache: the `cache` collection (blueprint §11.1, DATA-08).

One document per request: {_id: key, provider, value, created_at, expires_at}.
The key is a SHA-256 of the provider and the normalised request, so the same
search always hits the same entry. A TTL index deletes expired entries; reads
also check `expires_at`, because MongoDB's TTL sweep runs only about once a minute.

A broken cache must never break a search: errors are logged and treated as a miss.
"""

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from pymongo import ASCENDING, IndexModel

from app.core.db import Database

logger = logging.getLogger(__name__)

COLLECTION = "cache"
INDEXES = [
    IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl"),
    IndexModel([("provider", ASCENDING)], name="provider"),
]


def cache_key(provider: str, request: dict[str, Any]) -> str:
    canonical = json.dumps({"provider": provider, "request": request}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cache(Protocol):
    async def get(self, key: str) -> Any | None: ...

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None: ...


class MongoCache:
    def __init__(self, db: Database) -> None:
        self._entries = db[COLLECTION]

    async def get(self, key: str) -> Any | None:
        try:
            doc = await self._entries.find_one(
                {"_id": key, "expires_at": {"$gt": datetime.now(UTC)}}
            )
        except Exception:
            logger.warning("cache_read_failed", exc_info=True)
            return None
        return doc["value"] if doc else None

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        now = datetime.now(UTC)
        try:
            await self._entries.replace_one(
                {"_id": key},
                {"provider": provider, "value": value, "created_at": now, "expires_at": now + ttl},
                upsert=True,
            )
        except Exception:
            logger.warning("cache_write_failed", exc_info=True)


class NoCache:
    """For scripts and tests that want every call to reach the provider."""

    async def get(self, key: str) -> Any | None:
        return None

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        return None
