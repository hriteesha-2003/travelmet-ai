"""An in-memory `conversations` collection for the assistant's tests (T-301–T-304).

It follows the real one's rules: one chat per (user, trip), the newest MAX_MESSAGES
kept. The real one runs against MongoDB in tests/integration/test_conversations_mongodb.py.
"""

from datetime import datetime
from typing import Any

from app.core.db import Document
from app.modules.assistant.schemas import MAX_MESSAGES


class FakeChat:
    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], Document] = {}

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        doc = self.docs.get((user_id, trip_id))
        return {**doc, "messages": [dict(m) for m in doc["messages"]]} if doc else None

    async def append(
        self, *, user_id: str, trip_id: str, messages: list[dict[str, Any]], now: datetime
    ) -> None:
        doc = self.docs.setdefault(
            (user_id, trip_id), {"user_id": user_id, "trip_id": trip_id, "messages": []}
        )
        doc["messages"] = [*doc["messages"], *messages][-MAX_MESSAGES:]
        doc["updated_at"] = now

    async def remove(self, *, user_id: str, trip_id: str, message_id: str) -> None:
        doc = self.docs.get((user_id, trip_id))
        if doc:
            doc["messages"] = [m for m in doc["messages"] if m["id"] != message_id]

    def messages(self, user_id: str, trip_id: str) -> list[dict[str, Any]]:
        doc = self.docs.get((user_id, trip_id))
        return list(doc["messages"]) if doc else []
