"""Vectors of place texts in MongoDB (ADR 0072): no vector database is needed to rank
the few hundred places of one trip.

One document per (model, text): `_id` is a SHA-256 of both, so the text itself is not
stored, and a vector is embedded once and served to every trip that meets the place
again. Documents expire after EMBED_CACHE_DAYS (TTL on `expires_at`). Not user data:
nothing here names a user.
"""

import hashlib
import logging
from datetime import datetime, timedelta

from pymongo import ASCENDING, IndexModel

from app.core.db import Database

logger = logging.getLogger(__name__)

COLLECTION = "embeddings"
INDEXES = [IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl")]

Vector = list[float]


def vector_key(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()


class MongoVectorStore:
    def __init__(self, db: Database, *, keep: timedelta) -> None:
        self._vectors = db[COLLECTION]
        self._keep = keep

    async def get_many(self, keys: list[str], *, now: datetime) -> dict[str, Vector]:
        """The stored vectors among these keys. A read failure finds none: they are then
        embedded again, never invented."""
        if not keys:
            return {}
        try:
            cursor = self._vectors.find(
                {"_id": {"$in": keys}, "expires_at": {"$gt": now}}, {"vector": 1}
            )
            return {doc["_id"]: doc["vector"] async for doc in cursor}
        except Exception:
            logger.warning("vectors_read_failed", exc_info=True)
            return {}

    async def put_many(self, vectors: dict[str, Vector], *, model: str, now: datetime) -> None:
        if not vectors:
            return
        expires = now + self._keep
        try:
            for key, vector in vectors.items():
                await self._vectors.replace_one(
                    {"_id": key},
                    {"model": model, "vector": vector, "created_at": now, "expires_at": expires},
                    upsert=True,
                )
        except Exception:
            logger.warning("vectors_write_failed", exc_info=True)


class MemoryVectorStore:
    """For evaluation runs and tests: the same behaviour, kept in the process."""

    def __init__(self) -> None:
        self.vectors: dict[str, Vector] = {}

    async def get_many(self, keys: list[str], *, now: datetime) -> dict[str, Vector]:
        return {k: self.vectors[k] for k in keys if k in self.vectors}

    async def put_many(self, vectors: dict[str, Vector], *, model: str, now: datetime) -> None:
        self.vectors.update(vectors)
