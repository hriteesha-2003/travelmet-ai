"""In-memory stand-ins for the jobs and trips repositories and the job queue (T-119).

They follow the real repositories' rules, including "one active job per trip"; the
real ones run against MongoDB in tests/integration/test_jobs_mongodb.py.
"""

from datetime import datetime
from typing import Any

from bson import ObjectId

from app.core.db import Document
from app.core.errors import DependencyDown
from app.modules.jobs.repository import ActiveJobExists
from app.modules.jobs.schemas import ACTIVE_STATES


class FakeJobs:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    def _owned(self, user_id: str, job_id: str) -> Document | None:
        doc = self.docs.get(job_id)
        return doc if doc and doc["user_id"] == user_id else None

    async def insert(self, doc: Document) -> str:
        if any(
            d["trip_id"] == doc["trip_id"] and d["status"] in ACTIVE_STATES
            for d in self.docs.values()
        ):
            raise ActiveJobExists
        job_id = str(doc.setdefault("_id", ObjectId()))
        self.docs[job_id] = dict(doc)
        return job_id

    async def get(self, *, user_id: str, job_id: str) -> Document | None:
        doc = self._owned(user_id, job_id)
        return dict(doc) if doc else None

    async def active_for_trip(self, *, user_id: str, trip_id: str) -> Document | None:
        for doc in self.docs.values():
            if doc["user_id"] == user_id and doc["trip_id"] == trip_id:
                if doc["status"] in ACTIVE_STATES:
                    return dict(doc)
        return None

    async def claim(self, *, user_id: str, job_id: str, now: datetime) -> Document | None:
        doc = self._owned(user_id, job_id)
        if doc is None or doc["status"] not in ACTIVE_STATES:
            return None
        doc.update(status="running", attempts=doc["attempts"] + 1, updated_at=now)
        doc.setdefault("started_at", now)
        return dict(doc)

    async def finish(
        self,
        *,
        user_id: str,
        job_id: str,
        status: str,
        now: datetime,
        error: dict[str, str] | None = None,
        result: dict[str, Any] | None = None,
    ) -> bool:
        doc = self._owned(user_id, job_id)
        if doc is None or doc["status"] not in ACTIVE_STATES:
            return False
        doc.update(status=status, error=error, result=result, finished_at=now, updated_at=now)
        return True


class FakeTrips:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    def add(self, user_id: str, **over: Any) -> str:
        trip_id = str(ObjectId())
        doc: Document = {
            "_id": ObjectId(trip_id),
            "user_id": user_id,
            "destination": {"name": "Jaipur", "tz": "Asia/Kolkata", "tier": "curated"},
            "start_date": "2027-02-10",
            "end_date": "2027-02-12",
            "status": "draft",
            "current_version_id": None,
            "approved_version_id": None,
        }
        doc.update(over)
        self.docs[trip_id] = doc
        return trip_id

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        doc = self.docs.get(trip_id)
        return dict(doc) if doc and doc["user_id"] == user_id else None

    async def set_status(
        self, *, user_id: str, trip_id: str, status: str, now: datetime, only_if: str | None = None
    ) -> bool:
        doc = self.docs.get(trip_id)
        if doc is None or doc["user_id"] != user_id:
            return False
        if only_if is not None and doc["status"] != only_if:
            return False
        doc["status"] = status
        return True


class FakeQueue:
    """Records queued jobs. `alive` lists jobs a worker would still run."""

    def __init__(self) -> None:
        self.enqueued: list[tuple[str, str]] = []
        self.alive: set[str] = set()
        self.down = False  # enqueue and is_alive raise DependencyDown

    async def enqueue_generation(self, *, job_id: str, user_id: str) -> None:
        if self.down:
            raise DependencyDown("queue down")
        self.enqueued.append((job_id, user_id))
        self.alive.add(job_id)

    async def is_alive(self, job_id: str) -> bool:
        if self.down:
            raise DependencyDown("queue down")
        return job_id in self.alive
