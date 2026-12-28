"""The only code that touches `password_resets` (AUTH-06, §16.1).

A reset link carries a random token. Only its hash is stored, as for refresh tokens, so
a copy of the database can't be used to reset anyone's password. Each token works
once, for 30 minutes; MongoDB deletes it after that.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from bson import ObjectId
from fastapi import Depends
from pymongo import ASCENDING, IndexModel, ReturnDocument

from app.core.db import Database, DbDep

COLLECTION = "password_resets"

INDEXES = [
    IndexModel([("token_hash", ASCENDING)], unique=True, name="token_hash_unique"),
    IndexModel([("user_id", ASCENDING)], name="user_id"),
    IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl"),
]


@dataclass(frozen=True)
class ResetRecord:
    user_id: str


class ResetRepository:
    def __init__(self, db: Database) -> None:
        self._resets = db[COLLECTION]

    async def create(
        self, *, user_id: str, token_hash: str, now: datetime, expires_at: datetime
    ) -> None:
        """A new link replaces any earlier one: only the latest works."""
        await self._resets.delete_many({"user_id": user_id})
        await self._resets.insert_one(
            {
                "_id": ObjectId(),
                "user_id": user_id,
                "token_hash": token_hash,
                "created_at": now,
                "expires_at": expires_at,
                "used_at": None,
            }
        )

    async def use(self, token_hash: str, now: datetime) -> ResetRecord | None:
        """Mark a live token used and return it; None if it's unknown, used or expired.

        A compare-and-set: of two requests with the same token, only one gets it.
        """
        doc = await self._resets.find_one_and_update(
            {"token_hash": token_hash, "used_at": None, "expires_at": {"$gt": now}},
            {"$set": {"used_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return ResetRecord(user_id=doc["user_id"]) if doc else None

    async def delete_all(self, *, user_id: str) -> None:
        await self._resets.delete_many({"user_id": user_id})


def get_reset_repository(db: DbDep) -> ResetRepository:
    return ResetRepository(db)


ResetRepoDep = Annotated[ResetRepository, Depends(get_reset_repository)]
