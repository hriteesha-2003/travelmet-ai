"""What the worker runs for a generation job (§10, §13.1).

The job runner (app/workers/generation.py) owns the job's lifecycle: claiming it,
the whole-job timeout, the final status and the trip's status. A `PlanningWorkflow`
owns the work: load the trip, research, plan, validate, save a version. The worker
runs the LangGraph one (app/planning/graph.py); tests run fakes.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.planning.state import ReviewDecision

NodeEvent = Literal["started", "progress", "retrying", "completed", "failed"]


class Progress(Protocol):
    """Where nodes report what really happened (§13.2, PLAN-07): one event per call,
    e.g. node("completed", "research_places", "Found 38 candidate places", {"places": 38}).
    Messages come from real results, never from a script."""

    async def node(
        self, event: NodeEvent, node: str, message: str, data: dict[str, Any] | None = None
    ) -> None: ...


# T-206's whole-trip wishes (PLAN-09).
Modifier = Literal["cheaper", "more_relaxed", "more_attractions"]


@dataclass(frozen=True)
class Regenerate:
    """What a regeneration job changes (PLAN-09): one day of a version (T-205), or the
    whole trip with a modifier (T-206)."""

    version_id: str  # the version it starts from: the trip's current one when queued
    day: int | None  # None: every day
    modifier: Modifier | None = None
    # T-212 (PLAN-17): "Request changes" from review: the days to plan again (None:
    # `day`, or every day) and the traveller's note, which the Planner reads as data.
    days: tuple[int, ...] | None = None
    note: str | None = None


@dataclass(frozen=True)
class JobContext:
    """Internal ids only; nodes load what they need (the trip) themselves."""

    job_id: str
    user_id: str
    trip_id: str
    thread_id: str  # LangGraph checkpoint thread: one per generation run (§10.6)
    worker_try: int  # 1, or 2 when arq re-runs the job after a worker crash (§13.3)
    progress: Progress
    regenerate: Regenerate | None = None  # set for a `regenerate` job
    # T-208 (§13.4): asked between nodes; True means the user wants the job stopped.
    stop_requested: Callable[[], Awaitable[bool]] | None = None


@dataclass(frozen=True)
class WorkflowResult:
    version_id: str  # the itinerary version saved for review, or the one reviewed
    decision: Literal["approve", "reject"] | None = None  # set by a resumed review


# §17 "User sees" when the model fails. Every transport failure (timeout, unreachable,
# rate limited, bad request, unreadable body) is `llm_unavailable`; an answer that broke
# the schema even after its repair is `llm_invalid_output`.
LLM_FAILURES = {
    "llm_unavailable": "The planner is unavailable. Your trip is saved; try again.",
    "llm_invalid_output": "The planner couldn't produce a valid plan. Try again.",
}


def llm_failure_code(llm_error_code: str) -> str:
    """The job code for an `LlmError` code."""
    return "llm_invalid_output" if llm_error_code == "llm_invalid_output" else "llm_unavailable"


class PlanningFailed(Exception):
    """An expected failure with a stable code from §17, e.g. places_unavailable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class PlanningCancelled(Exception):
    """The user cancelled the job, and the run stopped at a node boundary (PLAN-10)."""


class PlanningWorkflow(Protocol):
    async def run(self, job: JobContext) -> WorkflowResult: ...

    async def resume(self, job: JobContext, review: ReviewDecision) -> WorkflowResult:
        """Resume the run's thread with the user's decision (T-130)."""
        ...
