"""The only code that touches `conversations` (§11.1, ASST-06, T-301).

One document per (user, trip). Every query names the user (AUTH-04). The TTL index
removes a conversation 180 days after its last message; deleting the trip or the
account removes it at once (app/modules/trips/deletion.py, users/account_repository.py).
"""

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends
from pymongo import ASCENDING, IndexModel

from app.core.db import Database, DbDep, Document
from app.modules.assistant.schemas import INACTIVE_DAYS, MAX_MESSAGES

COLLECTION = "conversations"

INDEXES = [
    IndexModel([("user_id", ASCENDING), ("trip_id", ASCENDING)], unique=True, name="user_trip"),
    IndexModel([("trip_id", ASCENDING)], name="trip_id"),
    IndexModel(
        [("updated_at", ASCENDING)],
        expireAfterSeconds=int(timedelta(days=INACTIVE_DAYS).total_seconds()),
        name="inactive_ttl",
    ),
]


class ConversationRepository:
    def __init__(self, db: Database) -> None:
        self._conversations = db[COLLECTION]

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        return await self._conversations.find_one(
            {"user_id": user_id, "trip_id": trip_id}, {"_id": 0}
        )

    async def append(
        self, *, user_id: str, trip_id: str, messages: list[dict[str, Any]], now: datetime
    ) -> None:
        """Add messages at the end, keeping the newest MAX_MESSAGES."""
        await self._conversations.update_one(
            {"user_id": user_id, "trip_id": trip_id},
            {
                "$push": {"messages": {"$each": messages, "$slice": -MAX_MESSAGES}},
                "$set": {"updated_at": now},
                "$setOnInsert": {"user_id": user_id, "trip_id": trip_id},
            },
            upsert=True,
        )

    async def remove(self, *, user_id: str, trip_id: str, message_id: str) -> None:
        """Take one message back out: a question no worker will answer (queue down)."""
        await self._conversations.update_one(
            {"user_id": user_id, "trip_id": trip_id},
            {"$pull": {"messages": {"id": message_id}}},
        )


def get_conversation_repo(db: DbDep) -> ConversationRepository:
    return ConversationRepository(db)


ConversationRepoDep = Annotated[ConversationRepository, Depends(get_conversation_repo)]
