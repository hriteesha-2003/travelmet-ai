"""Deleting an account and everything it owns, in one request (AUTH-07, §16.9).

Each repository is otherwise the only code that touches its collection. Deletion is
the exception: one list, here, of every collection that holds a user's data, so none
can be missed. `tests/unit/test_account_deletion.py` fails when a collection is
created that this list doesn't name, as owned or as shared.

Order matters: the data first, the user last. If a step fails, the account still
exists, and deleting again finishes the job.
"""

from typing import Annotated

from bson import ObjectId
from fastapi import Depends

from app.core.db import Database, DbDep
from app.llm import calls as llm_calls
from app.modules.assistant import repository as conversations
from app.modules.auth import repository as users
from app.modules.auth import resets_repository as resets
from app.modules.auth import sessions_repository as sessions
from app.modules.feedback import repository as feedback
from app.modules.itinerary import repository as versions
from app.modules.jobs import events as job_events
from app.modules.jobs import repository as jobs
from app.modules.jobs.schemas import ACTIVE_STATES
from app.modules.sharing import repository as shares
from app.modules.trips import repository as trips
from app.modules.users import preferences_repository as preferences
from app.planning import checkpointer

# Collections whose documents carry the owner's `user_id`.
BY_USER_ID: tuple[str, ...] = (
    job_events.COLLECTION,
    jobs.COLLECTION,
    versions.COLLECTION,
    versions.CANDIDATES,
    trips.COLLECTION,
    preferences.COLLECTION,
    resets.COLLECTION,
    sessions.COLLECTION,
    conversations.COLLECTION,  # T-301
    feedback.COLLECTION,  # T-306
    shares.COLLECTION,  # T-408
)
# Collections keyed by the user's jobs: the field that holds the job id. The model-call
# log holds no personal data, but it is still the user's (AUTH-07 deletes all of it).
BY_JOB: dict[str, str] = {
    llm_calls.COLLECTION: "job_id",
    checkpointer.COLLECTION: "thread_id",  # one checkpoint thread per job
    checkpointer.WRITES_COLLECTION: "thread_id",
}
# Collections with nobody's data in them, and why.
SHARED: dict[str, str] = {
    "cache": "provider answers (places, routes, weather, rates), keyed by the question",
    "embeddings": "vectors of place texts, keyed by a hash of model and text (ADR 0072)",
    "destinations": "the curated datasets, the same for everyone",
}


class AccountRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def has_active_job(self, *, user_id: str) -> bool:
        found = await self._db[jobs.COLLECTION].find_one(
            {"user_id": user_id, "status": {"$in": list(ACTIVE_STATES)}}, {"_id": 1}
        )
        return found is not None

    async def delete_all(self, *, user_id: str) -> dict[str, int]:
        """Everything of `user_id`, then the user. Documents deleted, by collection."""
        cursor = self._db[jobs.COLLECTION].find({"user_id": user_id}, {"_id": 1})
        job_ids = [str(doc["_id"]) async for doc in cursor]
        deleted: dict[str, int] = {}
        for collection, field in BY_JOB.items():
            if job_ids:
                result = await self._db[collection].delete_many({field: {"$in": job_ids}})
                deleted[collection] = result.deleted_count
        for collection in BY_USER_ID:
            result = await self._db[collection].delete_many({"user_id": user_id})
            deleted[collection] = result.deleted_count
        if ObjectId.is_valid(user_id):
            result = await self._db[users.COLLECTION].delete_one({"_id": ObjectId(user_id)})
            deleted[users.COLLECTION] = result.deleted_count
        return deleted


def get_account_repository(db: DbDep) -> AccountRepository:
    return AccountRepository(db)


AccountRepoDep = Annotated[AccountRepository, Depends(get_account_repository)]
