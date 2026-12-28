"""The only code that touches `refresh_tokens` (blueprint §11.1, §16.1).

A "family" is one sign-in: login starts it, every refresh adds the next token to
it and marks the previous one rotated. Presenting a rotated token again means it
was copied, so the whole family is revoked (AUTH-09).

Ownership: lookups by token hash cannot take a user_id (finding the user is what
the token is for); every other method does.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from bson import ObjectId
from fastapi import Depends
from pymongo import ASCENDING, IndexModel, ReturnDocument

from app.core.db import Database, DbDep, Document

COLLECTION = "refresh_tokens"

INDEXES = [
    IndexModel([("token_hash", ASCENDING)], unique=True, name="token_hash_unique"),
    IndexModel([("user_id", ASCENDING)], name="user_id"),
    IndexModel([("family_id", ASCENDING)], name="family_id"),
    # MongoDB deletes each document once its expires_at has passed (checked about
    # once a minute), so expired sessions clean themselves up.
    IndexModel([("expires_at", ASCENDING)], expireAfterSeconds=0, name="expires_at_ttl"),
]


@dataclass(frozen=True)
class RefreshTokenRecord:
    id: str
    user_id: str
    family_id: str
    expires_at: datetime
    rotated_at: datetime | None
    revoked: bool


def _to_record(doc: Document) -> RefreshTokenRecord:
    return RefreshTokenRecord(
        id=str(doc["_id"]),
        user_id=doc["user_id"],
        family_id=doc["family_id"],
        expires_at=doc["expires_at"],
        rotated_at=doc.get("rotated_at"),
        revoked=doc["revoked"],
    )


class RefreshTokenRepository:
    def __init__(self, db: Database) -> None:
        self._tokens = db[COLLECTION]

    async def create(
        self,
        *,
        user_id: str,
        family_id: str,
        token_hash: str,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        await self._tokens.insert_one(
            {
                "_id": ObjectId(),
                "user_id": user_id,
                "family_id": family_id,
                "token_hash": token_hash,
                "created_at": now,
                "expires_at": expires_at,
                "rotated_at": None,
                "revoked": False,
            }
        )

    async def find_by_hash(self, token_hash: str) -> RefreshTokenRecord | None:
        doc = await self._tokens.find_one({"token_hash": token_hash})
        return _to_record(doc) if doc else None

    async def mark_rotated(self, token_hash: str, now: datetime) -> bool:
        """Atomically mark a live token rotated. False if it was already used.

        The filter makes this a compare-and-set: of two requests racing with the
        same token, only one can win; the other is treated as reuse.
        """
        doc = await self._tokens.find_one_and_update(
            {"token_hash": token_hash, "rotated_at": None, "revoked": False},
            {"$set": {"rotated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return doc is not None

    async def revoke_family(self, *, user_id: str, family_id: str) -> int:
        result = await self._tokens.update_many(
            {"user_id": user_id, "family_id": family_id, "revoked": False},
            {"$set": {"revoked": True}},
        )
        return result.modified_count

    async def revoke_all(self, *, user_id: str, keep_family: str | None = None) -> int:
        """Every sign-in of this user but `keep_family`: after a password change, the
        other devices sign in again (AUTH-05); after a reset, all of them (AUTH-06)."""
        query: Document = {"user_id": user_id, "revoked": False}
        if keep_family is not None:
            query["family_id"] = {"$ne": keep_family}
        result = await self._tokens.update_many(query, {"$set": {"revoked": True}})
        return result.modified_count


def get_refresh_token_repository(db: DbDep) -> RefreshTokenRepository:
    return RefreshTokenRepository(db)


RefreshTokenRepoDep = Annotated[RefreshTokenRepository, Depends(get_refresh_token_repository)]
