"""The only code that touches the `users` collection (blueprint §11.1).

`users` is not a user-owned collection in the AUTH-04 sense: each document *is* the
user, so lookups are by its own id or email rather than by a `user_id` field.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from bson import ObjectId
from fastapi import Depends
from pymongo import ASCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, DbDep, Document

COLLECTION = "users"

INDEXES = [IndexModel([("email", ASCENDING)], unique=True, name="email_unique")]


class EmailTakenError(Exception):
    """An account with this email already exists."""


@dataclass(frozen=True)
class UserRecord:
    id: str
    name: str
    email: str
    password_hash: str
    created_at: datetime


def _to_record(doc: Document) -> UserRecord:
    return UserRecord(
        id=str(doc["_id"]),
        name=doc["name"],
        email=doc["email"],
        password_hash=doc["password_hash"],
        created_at=doc["created_at"],
    )


class UserRepository:
    def __init__(self, db: Database) -> None:
        self._users = db[COLLECTION]

    async def create(self, *, name: str, email: str, password_hash: str) -> UserRecord:
        """Insert a user. `email` must already be lowercased.

        The unique index is the real guard: two simultaneous sign-ups with the same
        email cannot both succeed, whatever the timing.
        """
        doc: Document = {
            "_id": ObjectId(),
            "name": name,
            "email": email,
            "password_hash": password_hash,
            # MongoDB stores milliseconds; trim now so the returned value matches the stored one.
            "created_at": datetime.now(UTC).replace(microsecond=0),
        }
        try:
            await self._users.insert_one(doc)
        except DuplicateKeyError:
            raise EmailTakenError from None
        return _to_record(doc)


def get_user_repository(db: DbDep) -> UserRepository:
    return UserRepository(db)


UserRepoDep = Annotated[UserRepository, Depends(get_user_repository)]
