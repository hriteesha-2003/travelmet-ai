"""Job and event shapes (§11.1 `jobs` and `job_events`, §11.2, §13.2, PLAT-01, PLAT-02)."""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.llm.metrics import LlmSummary
from app.planning.workflow import Modifier

# "assistant": one answer from the trip assistant (T-303); it never changes the trip.
JobType = Literal["generate", "resume_review", "regenerate", "assistant"]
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
    "assistant.delta",  # the next piece of the assistant's answer, in data.text (T-303)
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
    message_id: str | None = None  # assistant jobs: the reply saved in the chat (T-303)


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
    # T-208: the user asked a running job to stop; it ends at the next node (§13.4).
    cancel_requested: bool = False
    events: list[JobEvent]  # those after `?after=` (default: all), oldest first


class LlmCallRead(BaseModel):
    """One model call of a job (PLAT-04): what was asked of whom, what it cost, how it
    ended. Never the prompt or the answer (§16.6)."""

    node: str  # the graph node, e.g. "planner"
    # "repair": the one schema-repair retry (§17); "stream": an assistant answer (T-302)
    kind: Literal["generate", "repair", "stream"]
    attempt: int  # Planner attempt, 1 to 3 (§10.5)
    provider: str
    model: str
    input_tokens: int | None  # None: the provider reported no count
    output_tokens: int | None
    latency_ms: float
    outcome: str  # ok, invalid_output, truncated, llm_timeout, llm_unavailable, …
    at: datetime


class JobLlmCalls(BaseModel):
    """`GET /jobs/{id}/llm-calls`: a job's model calls, oldest first, and their totals."""

    job_id: str
    calls: list[LlmCallRead]
    summary: LlmSummary


class RegenerateRequest(BaseModel):
    """`POST /trips/{id}/regenerate` (§12.2): `day` with `target`, the day number
    (T-205), or `trip` with a `modifier` (T-206). Replacing one activity is
    `PATCH /versions/{vid}/activities/{aid}` (T-204)."""

    model_config = ConfigDict(extra="forbid")

    scope: Literal["day", "trip"]
    target: int | None = Field(default=None, ge=1, le=14)
    modifier: Modifier | None = None

    @model_validator(mode="after")
    def _matches_scope(self) -> Self:
        if self.scope == "day" and (self.target is None or self.modifier is not None):
            raise ValueError("a day needs its target, and takes no modifier")
        if self.scope == "trip" and (self.modifier is None or self.target is not None):
            raise ValueError("the whole trip needs a modifier, and takes no target")
        return self
