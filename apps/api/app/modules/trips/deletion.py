"""Deleting a trip and everything of it, in one request (TRIP-06, T-210).

Like account deletion (app/modules/users/account_repository.py), the list of what a
trip owns lives in one place, so nothing can be left behind:
- `BY_TRIP`: documents that carry the trip's id (its versions, candidate pool, jobs);
- `BY_JOB`: documents keyed by one of the trip's jobs (their events, model calls and
  checkpoint threads);
- `USER_LEVEL`: the user's own collections that no trip owns (preferences, sessions,
  ratings).
`tests/unit/test_trip_deletion.py` fails when a collection of the user's is in none of
these.

Every query also names the user (AUTH-04). Order matters: the data first, the trip
last. If a step fails, the trip still exists, and deleting again finishes the job.
"""

from typing import Annotated

from bson import ObjectId
from fastapi import Depends

from app.core.db import Database, DbDep
from app.modules.assistant import repository as conversations
from app.modules.auth import resets_repository as resets
from app.modules.auth import sessions_repository as sessions
from app.modules.feedback import repository as feedback
from app.modules.itinerary import repository as versions
from app.modules.jobs import events as job_events
from app.modules.jobs import repository as jobs
from app.modules.jobs.schemas import ACTIVE_STATES
from app.modules.sharing import repository as shares
from app.modules.trips import repository as trips
from app.modules.users import account_repository as accounts
from app.modules.users import preferences_repository as preferences

BY_TRIP: tuple[str, ...] = (
    versions.COLLECTION,
    versions.CANDIDATES,
    jobs.COLLECTION,
    conversations.COLLECTION,  # TRIP-06: the trip's assistant chat (T-301)
    shares.COLLECTION,  # its share link, which stops working (T-408)
)
BY_JOB: dict[str, str] = {job_events.COLLECTION: "job_id", **accounts.BY_JOB}
# Ratings are the user's, not the trip's (§16.9, T-306): they stay until the user
# clears them (T-308) or deletes the account.
USER_LEVEL: tuple[str, ...] = (
    preferences.COLLECTION,
    resets.COLLECTION,
    sessions.COLLECTION,
    feedback.COLLECTION,
)
# Collections in BY_JOB that also carry `user_id`, so their deletes can name the user.
_HAS_USER_ID = frozenset(accounts.BY_USER_ID)


class TripDeletion:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def has_active_job(self, *, user_id: str, trip_id: str) -> bool:
        found = await self._db[jobs.COLLECTION].find_one(
            {"user_id": user_id, "trip_id": trip_id, "status": {"$in": list(ACTIVE_STATES)}},
            {"_id": 1},
        )
        return found is not None

    async def delete_trip(self, *, user_id: str, trip_id: str) -> dict[str, int]:
        """Everything of the trip, then the trip. Documents deleted, by collection."""
        cursor = self._db[jobs.COLLECTION].find(
            {"user_id": user_id, "trip_id": trip_id}, {"_id": 1}
        )
        job_ids = [str(doc["_id"]) async for doc in cursor]
        deleted: dict[str, int] = {}
        for collection, field in BY_JOB.items():
            if job_ids:
                query: dict[str, object] = {field: {"$in": job_ids}}
                if collection in _HAS_USER_ID:
                    query["user_id"] = user_id
                result = await self._db[collection].delete_many(query)
                deleted[collection] = result.deleted_count
        for collection in BY_TRIP:
            result = await self._db[collection].delete_many(
                {"user_id": user_id, "trip_id": trip_id}
            )
            deleted[collection] = result.deleted_count
        if ObjectId.is_valid(trip_id):
            result = await self._db[trips.COLLECTION].delete_one(
                {"_id": ObjectId(trip_id), "user_id": user_id}
            )
            deleted[trips.COLLECTION] = result.deleted_count
        return deleted


def get_trip_deletion(db: DbDep) -> TripDeletion:
    return TripDeletion(db)


TripDeletionDep = Annotated[TripDeletion, Depends(get_trip_deletion)]
