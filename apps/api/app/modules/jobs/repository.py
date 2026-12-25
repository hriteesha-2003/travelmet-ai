"""The only code that touches the `jobs` collection (§11.1, PLAT-01).

Every query takes `user_id` (AUTH-04), including the worker's: the job payload carries
it. "One active job per trip" is enforced by MongoDB itself: a unique index on
`trip_id` that covers only queued and running jobs, so two simultaneous requests
cannot both insert one (`ActiveJobExists`). Finished jobs expire 30 days after they end.
"""

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, DbDep, Document
from app.core.ownership import owned_filter
from app.modules.jobs.schemas import ACTIVE_STATES, JobState

COLLECTION = "jobs"
RETENTION = timedelta(days=30)
INDEXES = [
    IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created_at"),
    IndexModel([("trip_id", ASCENDING), ("status", ASCENDING)], name="trip_status"),
    IndexModel(
        [("trip_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"status": {"$in": list(ACTIVE_STATES)}},
        name="one_active_job_per_trip",
    ),
    # TTL ignores documents without a date in finished_at, so active jobs never expire.
    IndexModel(
        [("finished_at", ASCENDING)],
        expireAfterSeconds=int(RETENTION.total_seconds()),
        name="finished_at_ttl",
    ),
]

_ACTIVE = {"$in": list(ACTIVE_STATES)}


class ActiveJobExists(Exception):
    """The trip already has a queued or running job."""


class JobRepository:
    def __init__(self, db: Database) -> None:
        self._jobs = db[COLLECTION]

    async def insert(self, doc: Document) -> str:
        try:
            result = await self._jobs.insert_one(doc)
        except DuplicateKeyError:
            raise ActiveJobExists from None
        return str(result.inserted_id)

    async def get(self, *, user_id: str, job_id: str) -> Document | None:
        query = owned_filter(user_id=user_id, resource_id=job_id)
        return await self._jobs.find_one(query) if query else None

    async def active_for_trip(self, *, user_id: str, trip_id: str) -> Document | None:
        return await self._jobs.find_one(
            {"user_id": user_id, "trip_id": trip_id, "status": _ACTIVE}
        )

    async def active_for_trips(self, *, user_id: str, trip_ids: list[str]) -> dict[str, str]:
        """Each trip's queued or running planning job id, for the trips that have one.
        An assistant answer (T-303) isn't planning, so it isn't listed."""
        if not trip_ids:
            return {}
        cursor = self._jobs.find(
            {
                "user_id": user_id,
                "trip_id": {"$in": trip_ids},
                "status": _ACTIVE,
                "type": {"$ne": "assistant"},
            },
            projection={"trip_id": 1},
        )
        return {doc["trip_id"]: str(doc["_id"]) async for doc in cursor}

    async def claim(self, *, user_id: str, job_id: str, now: datetime) -> Document | None:
        """Worker: mark a queued job running (or a running one re-run after a crash) and
        count the attempt. None if the job is gone or already finished."""
        query = owned_filter(user_id=user_id, resource_id=job_id)
        if query is None:
            return None
        update: list[dict[str, Any]] = [
            {
                "$set": {
                    "status": "running",
                    "attempts": {"$add": ["$attempts", 1]},
                    "started_at": {"$ifNull": ["$started_at", now]},
                    "updated_at": now,
                }
            }
        ]
        return await self._jobs.find_one_and_update(
            {**query, "status": _ACTIVE}, update, return_document=ReturnDocument.AFTER
        )

    async def finish(
        self,
        *,
        user_id: str,
        job_id: str,
        status: JobState,
        now: datetime,
        error: dict[str, str] | None = None,
        result: dict[str, Any] | None = None,
        only_from: tuple[JobState, ...] = ACTIVE_STATES,
    ) -> bool:
        """End an active job. False if it had already ended (e.g. marked lost meanwhile),
        or is not in one of `only_from` (cancelling a job no worker has claimed yet)."""
        query = owned_filter(user_id=user_id, resource_id=job_id)
        if query is None:
            return False
        outcome = await self._jobs.update_one(
            {**query, "status": {"$in": list(only_from)}},
            {
                "$set": {
                    "status": status,
                    "error": error,
                    "result": result,
                    "finished_at": now,
                    "updated_at": now,
                }
            },
        )
        return outcome.modified_count == 1

    async def request_cancel(self, *, user_id: str, job_id: str, now: datetime) -> bool:
        """Flag a running job for its worker to stop at the next node (§13.4). False if
        it is not running."""
        query = owned_filter(user_id=user_id, resource_id=job_id)
        if query is None:
            return False
        outcome = await self._jobs.update_one(
            {**query, "status": "running"},
            {"$set": {"cancel_requested_at": now, "updated_at": now}},
        )
        return outcome.matched_count == 1

    async def cancel_requested(self, *, user_id: str, job_id: str) -> bool:
        """Worker, between nodes: has the user asked this job to stop?"""
        query = owned_filter(user_id=user_id, resource_id=job_id)
        if query is None:
            return False
        doc = await self._jobs.find_one(
            {**query, "cancel_requested_at": {"$ne": None}}, projection={"_id": 1}
        )
        return doc is not None


def get_job_repo(db: DbDep) -> JobRepository:
    return JobRepository(db)


JobRepoDep = Annotated[JobRepository, Depends(get_job_repo)]
