"""Job and event shapes (§11.1 `jobs` and `job_events`, §11.2, §13.2, PLAT-01, PLAT-02)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

JobType = Literal["generate", "resume_review"]  # P1 adds regenerate and assistant
JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ACTIVE_STATES: tuple[JobState, ...] = ("queued", "running")


EventType = Literal[
    "job.queued",
    "job.started",
    "node.started",
    "node.progress",
    "node.retrying",
    "node.completed",
    "node.failed",
    "job.awaiting_review",
    "job.succeeded",
    "job.failed",
    "job.cancelled",
]
# After one of these the job writes nothing more, and a stream ends.
TERMINAL_EVENTS: frozenset[str] = frozenset(
    {"job.awaiting_review", "job.succeeded", "job.failed", "job.cancelled"}
)


class JobEvent(BaseModel):
    """One event, as stored, streamed (SSE `data`) and polled (§13.2)."""

    job_id: str
    seq: int  # strictly increasing per job; the SSE event id
    type: EventType
    node: str | None  # the graph node, for node.* events
    message: str  # plain language, from real results ("Found 38 candidate places")
    data: dict[str, Any]  # the numbers behind the message
    at: datetime


class JobAccepted(BaseModel):
    """`202` body of `POST /trips/{id}/generate`: poll `GET /jobs/{job_id}`."""

    job_id: str


class JobError(BaseModel):
    code: str  # stable, from §17: llm_unavailable, job_timeout, places_unavailable, ...
    message: str  # plain language, safe to show


class JobResult(BaseModel):
    version_id: str | None
    decision: Literal["approve", "reject"] | None = None  # resume_review jobs (T-130)


class Job(BaseModel):
    id: str
    trip_id: str
    type: JobType
    status: JobState
    attempts: int  # worker runs so far: 0 while queued, 2 after a crash retry
    error: JobError | None
    result: JobResult | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    updated_at: datetime
    events: list[JobEvent]  # those after `?after=` (default: all), oldest first
