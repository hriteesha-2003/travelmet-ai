"""In-memory stand-ins for the jobs and trips repositories, the job queue (T-119) and
the job event log (T-120).

They follow the real ones' rules, including "one active job per trip" and "seq is the
job's last plus one"; the real ones run against MongoDB and Redis in
tests/integration/test_jobs_mongodb.py, test_queue_redis.py and test_job_events.py.
"""

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any

from bson import ObjectId

from app.core.db import Document
from app.core.errors import DependencyDown
from app.modules.jobs.events import Listener, LocalDoorbell
from app.modules.jobs.repository import ActiveJobExists
from app.modules.jobs.schemas import ACTIVE_STATES, EventType, JobEvent
from app.planning.state import ReviewDecision
from app.planning.workflow import JobContext, WorkflowResult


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

    async def active_for_trips(self, *, user_id: str, trip_ids: list[str]) -> dict[str, str]:
        return {
            d["trip_id"]: str(d["_id"])
            for d in self.docs.values()
            if d["user_id"] == user_id
            and d["trip_id"] in trip_ids
            and d["status"] in ACTIVE_STATES
            and d.get("type") != "assistant"  # an answer isn't planning (T-303)
        }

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
        only_from: tuple[str, ...] = ACTIVE_STATES,
    ) -> bool:
        doc = self._owned(user_id, job_id)
        if doc is None or doc["status"] not in only_from:
            return False
        doc.update(status=status, error=error, result=result, finished_at=now, updated_at=now)
        return True

    async def request_cancel(self, *, user_id: str, job_id: str, now: datetime) -> bool:
        doc = self._owned(user_id, job_id)
        if doc is None or doc["status"] != "running":
            return False
        doc.update(cancel_requested_at=now, updated_at=now)
        return True

    async def cancel_requested(self, *, user_id: str, job_id: str) -> bool:
        doc = self._owned(user_id, job_id)
        return doc is not None and doc.get("cancel_requested_at") is not None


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
        self.enqueued: list[tuple[str, str]] = []  # generation jobs
        self.reviews: list[tuple[str, str]] = []  # resume_review jobs
        self.answers: list[tuple[str, str]] = []  # assistant jobs (T-303)
        self.alive: set[str] = set()
        self.down = False  # enqueue and is_alive raise DependencyDown

    async def enqueue_generation(self, *, job_id: str, user_id: str) -> None:
        if self.down:
            raise DependencyDown("queue down")
        self.enqueued.append((job_id, user_id))
        self.alive.add(job_id)

    async def enqueue_review(self, *, job_id: str, user_id: str) -> None:
        if self.down:
            raise DependencyDown("queue down")
        self.reviews.append((job_id, user_id))
        self.alive.add(job_id)

    async def enqueue_assistant(self, *, job_id: str, user_id: str) -> None:
        if self.down:
            raise DependencyDown("queue down")
        self.answers.append((job_id, user_id))
        self.alive.add(job_id)

    async def is_alive(self, job_id: str) -> bool:
        if self.down:
            raise DependencyDown("queue down")
        return job_id in self.alive


class FakeEvents:
    """The event log in memory, numbered like the real one, with an in-process doorbell."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, JobEvent]] = []  # (user_id, event), in write order
        self.doorbell = LocalDoorbell()
        self.down = False  # writes fail and return None, as when MongoDB is unreachable

    async def append(
        self,
        *,
        user_id: str,
        job_id: str,
        type: EventType,
        message: str,
        now: datetime,
        node: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> JobEvent | None:
        if self.down:
            return None
        seq = 1 + max((e.seq for _, e in self.rows if e.job_id == job_id), default=0)
        event = JobEvent(
            job_id=job_id, seq=seq, type=type, node=node, message=message, data=data or {}, at=now
        )
        self.rows.append((user_id, event))
        await self.doorbell.ring(job_id)
        return event

    async def after(
        self, *, user_id: str, job_id: str, after_seq: int, limit: int
    ) -> list[JobEvent]:
        found = [
            e for u, e in self.rows if u == user_id and e.job_id == job_id and e.seq > after_seq
        ]
        return sorted(found, key=lambda e: e.seq)[:limit]

    def listen(self, job_id: str) -> AbstractContextManager[Listener]:
        return self.doorbell.listen(job_id)

    def of(self, job_id: str) -> list[JobEvent]:
        return [e for _, e in self.rows if e.job_id == job_id]

    def types(self, job_id: str) -> list[str]:
        return [e.type for e in self.of(job_id)]


class GenerationOnly:
    """Base for fake workflows in generation tests: a review never reaches them."""

    async def resume(self, job: JobContext, review: ReviewDecision) -> WorkflowResult:
        raise AssertionError("a generation test ran a review")
