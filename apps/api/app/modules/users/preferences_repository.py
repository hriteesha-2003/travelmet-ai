"""The only code that touches `user_preferences` (§11.1): one document per user."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends
from pymongo import ASCENDING, IndexModel

from app.core.db import Database, DbDep, Document

COLLECTION = "user_preferences"

INDEXES = [IndexModel([("user_id", ASCENDING)], name="user_unique", unique=True)]


class PreferencesRepository:
    def __init__(self, db: Database) -> None:
        self._prefs = db[COLLECTION]

    async def get(self, *, user_id: str) -> Document | None:
        return await self._prefs.find_one({"user_id": user_id}, {"_id": 0, "user_id": 0})

    async def put(self, *, user_id: str, values: dict[str, Any], now: datetime) -> None:
        await self._prefs.update_one(
            {"user_id": user_id},
            {"$set": {**values, "saved_at": now}, "$setOnInsert": {"user_id": user_id}},
            upsert=True,
        )

    async def delete(self, *, user_id: str) -> int:
        result = await self._prefs.delete_many({"user_id": user_id})
        return result.deleted_count


def get_preferences_repo(db: DbDep) -> PreferencesRepository:
    return PreferencesRepository(db)


PreferencesRepoDep = Annotated[PreferencesRepository, Depends(get_preferences_repo)]
