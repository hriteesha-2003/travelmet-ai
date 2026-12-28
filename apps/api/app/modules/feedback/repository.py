"""The only code that touches `feedback` (§11.1, PERS-01, T-306).

One document per rated thing per user: `key` names the target, and rating it again
replaces the rating. Every query names the user (AUTH-04). Ratings are the user's,
not a trip's (§16.9): deleting a trip keeps them, deleting the account removes them
(app/modules/users/account_repository.py).
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, DbDep, Document
from app.core.ownership import owner_filter

COLLECTION = "feedback"

INDEXES = [
    IndexModel([("user_id", ASCENDING), ("target.type", ASCENDING)], name="user_target_type"),
    IndexModel([("user_id", ASCENDING), ("key", ASCENDING)], unique=True, name="user_target"),
    IndexModel(
        [("user_id", ASCENDING), ("trip_id", ASCENDING), ("updated_at", DESCENDING)],
        name="user_trip",
    ),
]


def target_key(target: dict[str, Any]) -> str:
    """One string per rated thing: a stop is only unique within its version."""
    kind = target["type"]
    if kind == "activity":
        return f"activity:{target['version_id']}:{target['id']}"
    if kind == "assistant_reply":
        return f"assistant_reply:{target['trip_id']}:{target['id']}"
    return f"{kind}:{target['id']}"


def _read(doc: Document) -> Document:
    out = {k: v for k, v in doc.items() if k not in ("_id", "user_id", "key")}
    out["id"] = str(doc["_id"])
    return out


class FeedbackRepository:
    def __init__(self, db: Database) -> None:
        self._feedback = db[COLLECTION]

    async def rate(self, *, user_id: str, fields: dict[str, Any], now: datetime) -> Document:
        """Save the user's rating of `fields["target"]`, replacing any earlier one."""
        key = target_key(fields["target"])
        query = {**owner_filter(user_id=user_id), "key": key}
        update = {
            "$set": {**fields, "updated_at": now},
            "$setOnInsert": {"user_id": user_id, "key": key, "created_at": now},
        }
        try:
            doc = await self._feedback.find_one_and_update(
                query, update, upsert=True, return_document=ReturnDocument.AFTER
            )
        except DuplicateKeyError:  # the same rating, sent twice at once: update the winner
            doc = await self._feedback.find_one_and_update(
                query, update, return_document=ReturnDocument.AFTER
            )
        assert doc is not None  # upserted, or the other request inserted it
        return _read(doc)

    async def find(
        self, *, user_id: str, trip_id: str | None, target_type: str | None, limit: int
    ) -> list[Document]:
        query: dict[str, Any] = owner_filter(user_id=user_id)
        if trip_id is not None:
            query["trip_id"] = trip_id
        if target_type is not None:
            query["target.type"] = target_type
        cursor = self._feedback.find(query).sort("updated_at", DESCENDING).limit(limit)
        return [_read(doc) async for doc in cursor]

    async def delete_for(self, *, user_id: str, target_type: str) -> int:
        """Delete the user's ratings of one kind of target. How many there were."""
        result = await self._feedback.delete_many(
            {**owner_filter(user_id=user_id), "target.type": target_type}
        )
        return int(result.deleted_count)


def get_feedback_repo(db: DbDep) -> FeedbackRepository:
    return FeedbackRepository(db)


FeedbackRepoDep = Annotated[FeedbackRepository, Depends(get_feedback_repo)]
