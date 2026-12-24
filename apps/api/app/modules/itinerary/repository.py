"""The only code that touches the `itinerary_versions` collection (§11.1, T-125).

Every query takes `user_id` (AUTH-04). A version is numbered 1, 2, 3… per trip; the
unique (trip_id, version) index makes two writers unable to take the same number.

Saving a generation is idempotent per job (§17: "a retry never duplicates a
version"): a unique index on `generation.job_id` allows one version per generation
job. When arq runs a job again after a crash (§13.3) and the graph repeats the save
step, the save finds that job's version and returns it instead of adding another.

Review (T-130, ITIN-02, ITIN-03): `decide` sets `approved` or `rejected` in one
conditional update, so only a version still under review changes, and approving one
with open critical issues (`needs_review`) needs the acknowledgement. Applying the same
review job again is a no-op. A newly approved version supersedes the trip's earlier
approved one (§11.2).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from bson import ObjectId
from fastapi import Depends
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, DbDep, Document
from app.core.ownership import owned_filter

COLLECTION = "itinerary_versions"
INDEXES = [
    IndexModel([("trip_id", ASCENDING), ("version", ASCENDING)], unique=True, name="trip_version"),
    IndexModel([("user_id", ASCENDING)], name="user_id"),
    IndexModel(
        [("generation.job_id", ASCENDING)],
        unique=True,
        partialFilterExpression={"generation.job_id": {"$exists": True}},
        name="one_version_per_job",
    ),
]
# The latest generation's candidates per trip, for replacing a stop (T-204, ITIN-05).
# Kept until the trip or account is deleted, unlike the checkpoints (30 days, §10.6).
CANDIDATES = "trip_candidates"
CANDIDATE_INDEXES = [
    IndexModel([("trip_id", ASCENDING)], unique=True, name="one_pool_per_trip"),
    IndexModel([("user_id", ASCENDING)], name="user_id"),
]
SAVE_TRIES = 5  # another writer taking the next number first is rare: one job per trip
REVIEWABLE = ("proposed", "needs_review")


@dataclass(frozen=True)
class SavedVersion:
    version_id: str
    version: int
    status: str
    created: bool  # False: this job's version was already saved (a retried save)


# What the version history (S12) reads of each version: enough to compare plans, not the plans.
SUMMARY_FIELDS = {
    "version": 1,
    "status": 1,
    "created_from": 1,
    "created_at": 1,
    "derived_from": 1,
    "issues.severity": 1,
    "budget.typical_minor": 1,
    "budget.currency": 1,
    "days.day": 1,
    "days.slots.id": 1,
    "days.slots.start": 1,
    "days.slots.place.id": 1,
}


# A review's decision → the version's status after it (§11.2, T-212).
DECIDED = {"approve": "approved", "reject": "rejected", "request_changes": "superseded"}


class VersionRepository:
    def __init__(self, db: Database) -> None:
        self._versions = db[COLLECTION]
        self._candidates = db[CANDIDATES]

    async def save_candidates(self, *, user_id: str, trip_id: str, pool: Document) -> None:
        """The trip's pool, replaced by each generation. Saving the same job's pool
        again changes nothing (a retried save step, §17)."""
        if (pool["user_id"], pool["trip_id"]) != (user_id, trip_id):
            raise ValueError("the pool must belong to this user and trip")
        await self._candidates.replace_one(
            {"user_id": user_id, "trip_id": trip_id}, pool, upsert=True
        )

    async def candidates(self, *, user_id: str, trip_id: str) -> Document | None:
        return await self._candidates.find_one({"user_id": user_id, "trip_id": trip_id})

    async def save_generated(
        self,
        *,
        user_id: str,
        trip_id: str,
        job_id: str,
        build: Callable[[int], Document],
    ) -> SavedVersion:
        """The job's version: the one already saved, or `build(next number)` inserted."""
        for _ in range(SAVE_TRIES):
            existing = await self.for_job(user_id=user_id, trip_id=trip_id, job_id=job_id)
            if existing is not None:
                return _saved(existing, created=False)
            number = await self._next_number(user_id=user_id, trip_id=trip_id)
            doc = build(number)
            if (doc["user_id"], doc["trip_id"], doc["generation"]["job_id"]) != (
                user_id,
                trip_id,
                job_id,
            ):
                raise ValueError("the version must belong to this user, trip and job")
            try:
                await self._versions.insert_one(doc)
            except DuplicateKeyError:
                continue  # this job's version, or this number, was saved meanwhile: look again
            return _saved(doc, created=True)
        raise RuntimeError(f"could not save a version for job {job_id}")

    async def for_job(self, *, user_id: str, trip_id: str, job_id: str) -> Document | None:
        return await self._versions.find_one(
            {"user_id": user_id, "trip_id": trip_id, "generation.job_id": job_id}
        )

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        query = owned_filter(user_id=user_id, resource_id=version_id)
        return await self._versions.find_one(query) if query else None

    async def list_for_trip(self, *, user_id: str, trip_id: str) -> list[Document]:
        """The trip's versions, newest first: only what the history list compares
        (`SUMMARY_FIELDS`), never the whole plans."""
        cursor = self._versions.find(
            {"user_id": user_id, "trip_id": trip_id},
            projection=SUMMARY_FIELDS,
            sort=[("version", DESCENDING)],
        )
        return [doc async for doc in cursor]

    async def decide(
        self, *, user_id: str, version_id: str, review: Document, now: datetime
    ) -> Document | None:
        """Approve or reject a version under review, or mark it superseded by the plan
        its "request changes" made (T-212); None if it can't be (decided by another
        job, or a needs_review approval without the acknowledgement)."""
        query = owned_filter(user_id=user_id, resource_id=version_id)
        if query is None:
            return None
        approve = review["decision"] == "approve"
        allowed = ["proposed"] if approve and not review["acknowledged_issues"] else REVIEWABLE
        query["$or"] = [
            {"status": {"$in": list(allowed)}},
            {"review.job_id": review["job_id"]},  # this job applied it already
        ]
        status = DECIDED[review["decision"]]
        return await self._versions.find_one_and_update(
            query,
            {"$set": {"status": status, "review": review, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )

    async def supersede_approved(
        self, *, user_id: str, trip_id: str, keep: str, now: datetime
    ) -> int:
        """Mark the trip's other approved versions superseded (§11.2)."""
        result = await self._versions.update_many(
            {
                "user_id": user_id,
                "trip_id": trip_id,
                "status": "approved",
                "_id": {"$ne": ObjectId(keep)},
            },
            {"$set": {"status": "superseded", "updated_at": now}},
        )
        return result.modified_count

    async def save_derived(
        self, *, user_id: str, trip_id: str, build: Callable[[int], Document]
    ) -> SavedVersion:
        """A new version made from another (an edit of an approved one, a restore, an
        assistant change; §11.3): `build(next number)`, inserted."""
        for _ in range(SAVE_TRIES):
            number = await self._next_number(user_id=user_id, trip_id=trip_id)
            doc = build(number)
            if (doc["user_id"], doc["trip_id"]) != (user_id, trip_id) or "generation" in doc:
                raise ValueError("a derived version belongs to this user and trip, with no job")
            try:
                await self._versions.insert_one(doc)
            except DuplicateKeyError:
                continue  # another writer took this number: take the next
            return _saved(doc, created=True)
        raise RuntimeError(f"could not save a version for trip {trip_id}")

    async def edit_in_place(
        self, *, user_id: str, version_id: str, revision: int, changes: Document, now: datetime
    ) -> Document | None:
        """Edit a version still under review (§11.3: no new version per drag). Only if it
        is still at `revision` and under review; None otherwise, and nothing changes."""
        query = owned_filter(user_id=user_id, resource_id=version_id)
        if query is None:
            return None
        query |= {"revision": revision if revision else {"$in": [0, None]}}
        query["status"] = {"$in": list(REVIEWABLE)}
        return await self._versions.find_one_and_update(
            query,
            {"$set": {**changes, "revision": revision + 1, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )

    async def _next_number(self, *, user_id: str, trip_id: str) -> int:
        latest = await self._versions.find_one(
            {"user_id": user_id, "trip_id": trip_id},
            projection={"version": 1},
            sort=[("version", DESCENDING)],
        )
        return int(latest["version"]) + 1 if latest else 1


def _saved(doc: Document, *, created: bool) -> SavedVersion:
    return SavedVersion(str(doc["_id"]), int(doc["version"]), str(doc["status"]), created)


def get_version_repo(db: DbDep) -> VersionRepository:
    return VersionRepository(db)


VersionRepoDep = Annotated[VersionRepository, Depends(get_version_repo)]
