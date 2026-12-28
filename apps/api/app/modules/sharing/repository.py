"""MongoDB access for share links (ITIN-07, T-408). Every owner query takes user_id."""

from datetime import datetime
from typing import Annotated

from fastapi import Depends
from pymongo import ASCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, DbDep, Document

COLLECTION = "shares"

INDEXES = [
    IndexModel([("token", ASCENDING)], unique=True, name="token"),
    IndexModel([("user_id", ASCENDING), ("trip_id", ASCENDING)], unique=True, name="user_trip"),
]


class ShareRepository:
    """One link per trip at most. The token is stored as issued, so its owner can copy
    the link again (ADR 0065)."""

    def __init__(self, db: Database) -> None:
        self._shares = db[COLLECTION]

    async def get_for(self, *, user_id: str, trip_id: str) -> Document | None:
        return await self._shares.find_one({"user_id": user_id, "trip_id": trip_id})

    async def create(self, *, user_id: str, trip_id: str, token: str, now: datetime) -> Document:
        """The trip's link: this new one, or the one a request a moment earlier made."""
        doc: Document = {"user_id": user_id, "trip_id": trip_id, "token": token, "created_at": now}
        try:
            await self._shares.insert_one(doc)
        except DuplicateKeyError:
            existing = await self.get_for(user_id=user_id, trip_id=trip_id)
            if existing is None:  # a token clash, at 256 bits: never in practice
                raise
            return existing
        return doc

    async def delete_for(self, *, user_id: str, trip_id: str) -> bool:
        result = await self._shares.delete_one({"user_id": user_id, "trip_id": trip_id})
        return result.deleted_count > 0

    async def find_token(self, token: str) -> Document | None:
        """The link a stranger opened. Public: the token is the only key."""
        return await self._shares.find_one({"token": token})


def get_share_repo(db: DbDep) -> ShareRepository:
    return ShareRepository(db)


ShareRepoDep = Annotated[ShareRepository, Depends(get_share_repo)]
