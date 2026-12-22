"""What the worker runs for a generation job (§10, §13.1).

The job runner (app/workers/generation.py) owns the job's lifecycle: claiming it,
the whole-job timeout, the final status and the trip's status. A `PlanningWorkflow`
owns the work: load the trip, research, plan, validate, save a version. T-121 brings
the LangGraph workflow; until then `PlannerNotReady` stands in and fails honestly,
so no job ever reports a plan that was not made.
"""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

NodeEvent = Literal["started", "progress", "retrying", "completed", "failed"]


class Progress(Protocol):
    """Where nodes report what really happened (§13.2, PLAN-07): one event per call,
    e.g. node("completed", "research_places", "Found 38 candidate places", {"places": 38}).
    Messages come from real results, never from a script."""

    async def node(
        self, event: NodeEvent, node: str, message: str, data: dict[str, Any] | None = None
    ) -> None: ...


@dataclass(frozen=True)
class JobContext:
    """Internal ids only; nodes load what they need (the trip) themselves."""

    job_id: str
    user_id: str
    trip_id: str
    thread_id: str  # LangGraph checkpoint thread: one per generation run (§10.6)
    worker_try: int  # 1, or 2 when arq re-runs the job after a worker crash (§13.3)
    progress: Progress


@dataclass(frozen=True)
class WorkflowResult:
    version_id: str  # the itinerary version saved for review


class PlanningFailed(Exception):
    """An expected failure with a stable code from §17, e.g. places_unavailable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class PlanningWorkflow(Protocol):
    async def run(self, job: JobContext) -> WorkflowResult: ...


class PlannerNotReady:
    """Placeholder until the planning graph exists (T-121–T-125)."""

    async def run(self, job: JobContext) -> WorkflowResult:
        raise PlanningFailed("planner_not_ready", "Trip planning isn't available yet.")
