"""Job shapes (§11.1 `jobs`, §11.2 job states, PLAT-01)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

JobType = Literal["generate", "resume_review"]  # P1 adds regenerate and assistant
JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ACTIVE_STATES: tuple[JobState, ...] = ("queued", "running")


class JobAccepted(BaseModel):
    """`202` body of `POST /trips/{id}/generate`: poll `GET /jobs/{job_id}`."""

    job_id: str


class JobError(BaseModel):
    code: str  # stable, from §17: llm_unavailable, job_timeout, places_unavailable, ...
    message: str  # plain language, safe to show


class JobResult(BaseModel):
    version_id: str | None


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
