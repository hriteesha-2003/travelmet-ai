"""In-memory stores for an evaluation run (T-402): the trip, its versions and the
curated datasets, so the planning graph runs whole without MongoDB. Versions follow the
repository's rule, one per job, so a run's save behaves as in production."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from bson import ObjectId

from app.core.db import Document
from app.modules.destinations.dataset import (
    DATA_DIR,
    Dataset,
    Defaults,
    load_dataset,
    load_defaults,
)
from app.modules.itinerary.repository import SavedVersion
from app.modules.itinerary.schemas import ItineraryVersion


class MemoryTrips:
    def __init__(self, trip: Document) -> None:
        self.trip = trip

    def _mine(self, user_id: str, trip_id: str) -> Document | None:
        doc = self.trip
        return doc if (doc["user_id"], str(doc["_id"])) == (user_id, trip_id) else None

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        doc = self._mine(user_id, trip_id)
        return dict(doc) if doc else None

    async def set_current_version(
        self, *, user_id: str, trip_id: str, version_id: str, now: datetime, fresh: bool = False
    ) -> bool:
        doc = self._mine(user_id, trip_id)
        if doc is not None:
            doc["current_version_id"] = version_id
            if fresh:
                doc["out_of_date"] = False
        return doc is not None

    async def set_review_outcome(
        self,
        *,
        user_id: str,
        trip_id: str,
        status: str,
        approved_version_id: str | None,
        now: datetime,
    ) -> bool:
        raise NotImplementedError("an evaluation run stops at review")


class MemoryVersions:
    def __init__(self) -> None:
        self.docs: list[Document] = []
        self.pools: dict[str, Document] = {}

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        return next(
            (d for d in self.docs if str(d["_id"]) == version_id and d["user_id"] == user_id),
            None,
        )

    async def save_candidates(self, *, user_id: str, trip_id: str, pool: Document) -> None:
        self.pools[trip_id] = pool

    async def save_generated(
        self, *, user_id: str, trip_id: str, job_id: str, build: Callable[[int], Document]
    ) -> SavedVersion:
        existing = next((d for d in self.docs if d["generation"]["job_id"] == job_id), None)
        if existing is not None:
            return SavedVersion(existing["_id"], existing["version"], existing["status"], False)
        doc = {**build(len(self.docs) + 1), "_id": str(ObjectId())}
        self.docs.append(doc)
        return SavedVersion(doc["_id"], doc["version"], doc["status"], True)

    async def decide(
        self, *, user_id: str, version_id: str, review: Document, now: datetime
    ) -> Document | None:
        raise NotImplementedError("an evaluation run stops at review")

    async def supersede_approved(
        self, *, user_id: str, trip_id: str, keep: str, now: datetime
    ) -> int:
        raise NotImplementedError("an evaluation run stops at review")

    def last(self) -> ItineraryVersion | None:
        if not self.docs:
            return None
        doc = self.docs[-1]
        return ItineraryVersion.model_validate({k: v for k, v in doc.items() if k != "_id"})


class DatasetFiles:
    """The curated datasets as data/destinations holds them. The app reads the copies
    that scripts/seed_destinations.py puts in MongoDB; a run needs no database."""

    def __init__(self, data_dir: Path = DATA_DIR) -> None:
        self.data_dir = data_dir

    async def dataset(self, slug: str) -> Dataset | None:
        path = self.data_dir / f"{slug}.yaml"
        return load_dataset(path) if path.is_file() else None

    async def defaults(self) -> Defaults | None:
        return load_defaults(self.data_dir)
