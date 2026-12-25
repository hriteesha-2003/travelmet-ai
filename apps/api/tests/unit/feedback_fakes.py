"""An in-memory `feedback` collection (T-306), following the real one's rules: one
rating per user per target, replaced when rated again. The real one runs against
MongoDB in tests/integration/test_feedback_mongodb.py."""

from datetime import datetime
from typing import Any

from bson import ObjectId

from app.core.db import Document
from app.modules.feedback.repository import target_key


class FakeRatings:
    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], Document] = {}

    async def rate(self, *, user_id: str, fields: dict[str, Any], now: datetime) -> Document:
        key = target_key(fields["target"])
        found = self.docs.get((user_id, key))
        doc = {**(found or {"_id": ObjectId(), "created_at": now}), **fields, "updated_at": now}
        self.docs[(user_id, key)] = {**doc, "user_id": user_id, "key": key}
        return self._read(doc)

    async def find(
        self, *, user_id: str, trip_id: str | None, target_type: str | None, limit: int
    ) -> list[Document]:
        found = [
            doc
            for (owner, _), doc in self.docs.items()
            if owner == user_id
            and (trip_id is None or doc["trip_id"] == trip_id)
            and (target_type is None or doc["target"]["type"] == target_type)
        ]
        found.sort(key=lambda d: d["updated_at"], reverse=True)
        return [self._read(doc) for doc in found[:limit]]

    async def delete_for(self, *, user_id: str, target_type: str) -> int:
        gone = [
            k
            for k, d in self.docs.items()
            if k[0] == user_id and d["target"]["type"] == target_type
        ]
        for key in gone:
            del self.docs[key]
        return len(gone)

    def of(self, user_id: str) -> list[Document]:
        return [doc for (owner, _), doc in self.docs.items() if owner == user_id]

    @staticmethod
    def _read(doc: Document) -> Document:
        out = {k: v for k, v in doc.items() if k not in ("_id", "user_id", "key")}
        return {**out, "id": str(doc["_id"])}
