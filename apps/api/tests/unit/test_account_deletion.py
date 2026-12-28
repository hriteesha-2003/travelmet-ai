"""T-309 check: deleting an account removes its data from every collection (AUTH-07).

Two parts. Every collection the app creates must be named in the deletion list, as
the user's or as shared, so a new collection can't be forgotten. Then a delete on an
in-memory database, seeded in every collection for two users, leaves nothing of one
and everything of the other. The integration test does the same against MongoDB.
"""

import asyncio
from typing import Any

from bson import ObjectId

from app.main import INDEXES
from app.modules.users.account_repository import (
    BY_JOB,
    BY_USER_ID,
    SHARED,
    AccountRepository,
)

ASHA, RAVI = str(ObjectId()), str(ObjectId())
JOBS = {ASHA: [str(ObjectId()), str(ObjectId())], RAVI: [str(ObjectId())]}


def matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
    for field, want in query.items():
        have = doc.get(field)
        if isinstance(want, dict) and "$in" in want:
            if have not in want["$in"]:
                return False
        elif have != want:
            return False
    return True


class Result:
    def __init__(self, deleted_count: int) -> None:
        self.deleted_count = deleted_count


class Cursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = iter(docs)

    def __aiter__(self) -> "Cursor":
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self._docs)
        except StopIteration:
            raise StopAsyncIteration from None


class Collection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    def find(self, query: dict[str, Any], _projection: object = None) -> Cursor:
        return Cursor([d for d in self.docs if matches(d, query)])

    async def find_one(self, query: dict[str, Any], _projection: object = None) -> Any:
        return next((d for d in self.docs if matches(d, query)), None)

    async def delete_many(self, query: dict[str, Any]) -> Result:
        kept = [d for d in self.docs if not matches(d, query)]
        deleted, self.docs = len(self.docs) - len(kept), kept
        return Result(deleted)

    async def delete_one(self, query: dict[str, Any]) -> Result:
        for i, doc in enumerate(self.docs):
            if matches(doc, query):
                del self.docs[i]
                return Result(1)
        return Result(0)


class MemoryDb(dict[str, Collection]):
    def __missing__(self, name: str) -> Collection:
        self[name] = Collection()
        return self[name]


def seeded() -> MemoryDb:
    """Every collection the app creates, with documents of both users in each that
    holds user data, the way the app stores them."""
    db = MemoryDb()
    for user in (ASHA, RAVI):
        db["users"].docs.append({"_id": ObjectId(user), "email": f"{user}@example.com"})
        for job in JOBS[user]:
            db["jobs"].docs.append({"_id": ObjectId(job), "user_id": user, "status": "succeeded"})
            for collection, field in BY_JOB.items():
                db[collection].docs.append({"_id": ObjectId(), field: job})
        for collection in BY_USER_ID:
            if collection != "jobs":
                db[collection].docs.append({"_id": ObjectId(), "user_id": user})
    for collection in SHARED:
        db[collection].docs.append({"_id": ObjectId(), "key": "shared"})
    return db


def belongs_to(doc: dict[str, Any], user: str) -> bool:
    return (
        doc.get("_id") == ObjectId(user)
        or doc.get("user_id") == user
        or any(doc.get(field) in JOBS[user] for field in BY_JOB.values())
    )


def test_every_collection_is_named_as_the_users_or_as_shared() -> None:
    named = [*BY_USER_ID, *BY_JOB, *SHARED, "users"]
    assert len(named) == len(set(named)), "a collection is named twice"
    assert set(INDEXES) == set(named), (
        "every collection needs a place in app/modules/users/account_repository.py"
    )


def test_deleting_leaves_nothing_of_the_user_and_everything_of_others() -> None:
    db = seeded()
    before = {name: len(c.docs) for name, c in db.items()}

    deleted = asyncio.run(AccountRepository(db).delete_all(user_id=ASHA))  # type: ignore[arg-type]

    for name, collection in db.items():
        assert not [d for d in collection.docs if belongs_to(d, ASHA)], name
        if name in SHARED:
            assert len(collection.docs) == before[name], name
        else:
            assert [d for d in collection.docs if belongs_to(d, RAVI)], name
    assert deleted["users"] == 1
    assert deleted["jobs"] == 2 and deleted["llm_calls"] == 2


def test_an_active_job_is_seen() -> None:
    db = seeded()
    accounts = AccountRepository(db)  # type: ignore[arg-type]
    assert not asyncio.run(accounts.has_active_job(user_id=ASHA))
    db["jobs"].docs[0]["status"] = "running"
    assert asyncio.run(accounts.has_active_job(user_id=ASHA))
    assert not asyncio.run(accounts.has_active_job(user_id=RAVI))
