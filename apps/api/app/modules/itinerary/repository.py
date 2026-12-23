"""The only code that touches the `itinerary_versions` collection (§11.1, T-125).

Every query takes `user_id` (AUTH-04). A version is numbered 1, 2, 3… per trip; the
unique (trip_id, version) index makes two writers unable to take the same number.

Saving a generation is idempotent per job (§17: "a retry never duplicates a
version"): a unique index on `generation.job_id` allows one version per generation
job. When arq runs a job again after a crash (§13.3) and the graph repeats the save
step, the save finds that job's version and returns it instead of adding another.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from app.core.db import Database, Document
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
SAVE_TRIES = 5  # another writer taking the next number first is rare: one job per trip


@dataclass(frozen=True)
class SavedVersion:
    version_id: str
    version: int
    status: str
    created: bool  # False: this job's version was already saved (a retried save)


class VersionRepository:
    def __init__(self, db: Database) -> None:
        self._versions = db[COLLECTION]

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

    async def _next_number(self, *, user_id: str, trip_id: str) -> int:
        latest = await self._versions.find_one(
            {"user_id": user_id, "trip_id": trip_id},
            projection={"version": 1},
            sort=[("version", DESCENDING)],
        )
        return int(latest["version"]) + 1 if latest else 1


def _saved(doc: Document, *, created: bool) -> SavedVersion:
    return SavedVersion(str(doc["_id"]), int(doc["version"]), str(doc["status"]), created)
