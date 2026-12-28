"""The planning graph (§10.1, PLAN-02) and the workflow the worker runs (§13.1).

    load_context → research_places → fetch_weather ∥ estimate_costs → cluster_days
        → planner ⇄ validate → save_version → human_review ⏸ → apply_decision

Revision routing (§10.5, PLAN-08): after `validate`, days with critical issues go
back to the Planner while fewer than 3 attempts have run; otherwise the plan goes on
with its issues. After `planner`, an attempt whose answer broke the schema tries
again while attempts remain; once they are used up, the last good draft goes on.
`save_version` stores the plan as a version, `proposed` or `needs_review` (T-125).

Each node returns a partial update of `PlanState`; LangGraph saves a checkpoint
after every step (`durability="sync"`: written before the next step starts), keyed
by the job's thread id. When arq runs a crashed job again (§13.3), the run resumes
from the last checkpoint: finished nodes are not repeated, and a parallel branch
that had finished keeps its result.

Human review (§10.6, PLAN-13, T-130): `human_review` interrupts the run, and the
generation job ends there. A `resume_review` job later resumes the same thread with
the user's decision (`GraphWorkflow.resume`), and `apply_decision` records it. If the
thread's checkpoints have expired (30 days), the decision is applied directly.

Cancellation (§13.4, PLAN-10, T-208): `run` streams the graph and, after each node
before the save, asks whether the user cancelled. If so it stops there, before the next
node starts, and raises `PlanningCancelled`; a model call under way has already
finished by then. Once `save_version` has run the version exists, and the run goes on
to review.

Node names are the stage names the planning screen shows (§S6).
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot
from langsmith import tracing_context

from app.planning.deps import PlanDeps, Services
from app.planning.nodes.clusters import cluster_days
from app.planning.nodes.context import load_context
from app.planning.nodes.costs import estimate_costs
from app.planning.nodes.planner import planner
from app.planning.nodes.research import research_places
from app.planning.nodes.review import APPLY_NODE, REVIEW_NODE, apply_decision, human_review
from app.planning.nodes.save import save_version
from app.planning.nodes.validate import validate
from app.planning.nodes.weather import fetch_weather
from app.planning.review import apply_review
from app.planning.rules import MAX_ATTEMPTS
from app.planning.state import PlanState, ReviewDecision, Saved
from app.planning.workflow import JobContext, PlanningCancelled, PlanningFailed, WorkflowResult

logger = logging.getLogger(__name__)

Graph = CompiledStateGraph[PlanState, PlanDeps, PlanState, PlanState]

# After these a cancel is too late: the version is saved (T-208).
PAST_CANCELLING = frozenset({"save_version", REVIEW_NODE, APPLY_NODE, "__interrupt__"})


def build_graph() -> StateGraph[PlanState, PlanDeps, PlanState, PlanState]:
    graph = StateGraph(PlanState, context_schema=PlanDeps)
    graph.add_node("load_context", load_context)
    graph.add_node("research_places", research_places)
    graph.add_node("fetch_weather", fetch_weather)
    graph.add_node("estimate_costs", estimate_costs)
    graph.add_node("cluster_days", cluster_days)
    graph.add_node("planner", planner)
    graph.add_node("validate", validate)
    graph.add_node("save_version", save_version)
    graph.add_node(REVIEW_NODE, human_review)
    graph.add_node(APPLY_NODE, apply_decision)
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "research_places")
    # Weather and costs run in parallel (§10.2); costs need the candidates' ids.
    graph.add_edge("research_places", "fetch_weather")
    graph.add_edge("research_places", "estimate_costs")
    graph.add_edge(["fetch_weather", "estimate_costs"], "cluster_days")  # after both
    graph.add_edge("cluster_days", "planner")
    graph.add_conditional_edges("planner", after_planner, ["validate", "planner", "save_version"])
    graph.add_conditional_edges("validate", after_validate, ["planner", "save_version"])
    graph.add_edge("save_version", REVIEW_NODE)
    graph.add_edge(REVIEW_NODE, APPLY_NODE)
    graph.add_edge(APPLY_NODE, END)
    return graph


def after_planner(state: PlanState) -> str:
    attempts = state["attempts"]
    if attempts.last_ok:
        return "validate"
    # The answer broke the schema: try again, or keep the last checked draft.
    return "planner" if attempts.made < MAX_ATTEMPTS else "save_version"


def after_validate(state: PlanState) -> str:
    """Critical issues a revision can fix, and attempts left: revise those days."""
    revise = state["issues"].replan and state["attempts"].made < MAX_ATTEMPTS
    return "planner" if revise else "save_version"


class GraphWorkflow:
    """The `PlanningWorkflow` the worker runs: one graph thread per job."""

    def __init__(self, services: Services, checkpointer: BaseCheckpointSaver[Any]) -> None:
        self._services = services
        self._graph: Graph = build_graph().compile(checkpointer=checkpointer)

    async def run(self, job: JobContext) -> WorkflowResult:
        config: RunnableConfig = {"configurable": {"thread_id": job.thread_id}}
        deps = PlanDeps(services=self._services, job=job)
        # §16.8: nothing about a run (trip, prompts) may go to LangSmith, whatever the
        # environment says. LangGraph traces only through it.
        with tracing_context(enabled=False):
            saved = await self._graph.aget_state(config)
            if waiting_for_review(saved):  # it got there before the worker stopped
                state = saved.values
            elif saved.next:  # a run that stopped part-way: carry on from its checkpoint
                logger.info("graph_resumed", extra={"job_id": job.job_id, "next": list(saved.next)})
                state = await self._drive(None, config, deps, job)
            elif saved.values:  # it finished before the worker stopped: use what it made
                state = saved.values
            else:
                state = await self._drive({}, config, deps, job)
        return result_of(state)

    async def _drive(
        self, start: Any, config: RunnableConfig, deps: PlanDeps, job: JobContext
    ) -> dict[str, Any]:
        """Run the graph node by node, stopping between nodes if the user cancels."""
        # astream is an async generator; aclosing stops it cleanly when we raise.
        steps = cast(
            AsyncGenerator[dict[str, Any]],
            self._graph.astream(
                start, config, context=deps, durability="sync", stream_mode="updates"
            ),
        )
        async with aclosing(steps):
            async for update in steps:
                if PAST_CANCELLING.isdisjoint(update) and job.stop_requested is not None:
                    if await job.stop_requested():
                        logger.info(
                            "graph_cancelled", extra={"job_id": job.job_id, "after": list(update)}
                        )
                        raise PlanningCancelled
        return dict((await self._graph.aget_state(config)).values)

    async def resume(self, job: JobContext, review: ReviewDecision) -> WorkflowResult:
        """Resume the run with the user's decision; `job.thread_id` is the generation's."""
        config: RunnableConfig = {"configurable": {"thread_id": job.thread_id}}
        deps = PlanDeps(services=self._services, job=job)
        decided = WorkflowResult(version_id=review.version_id, decision=review.decision)
        with tracing_context(enabled=False):
            snapshot = await self._graph.aget_state(config)
            if not snapshot.values:  # §10.6: the checkpoints expired; apply it directly
                logger.info("review_thread_expired", extra={"job_id": job.job_id})
                await apply_review(self._services, job, review, thread_expired=True)
                return decided
            if snapshot.next and not waiting_for_review(snapshot):
                if snapshot.next == (APPLY_NODE,):
                    # An earlier review job stopped before applying its decision: this
                    # job's decision is the one to apply.
                    await self._graph.aupdate_state(config, {"review": review}, as_node=REVIEW_NODE)
                # Finish what a crash cut off (the save, or applying the decision).
                await self._graph.ainvoke(None, config, context=deps, durability="sync")
                snapshot = await self._graph.aget_state(config)
            if waiting_for_review(snapshot):
                await self._graph.ainvoke(
                    Command(resume=review.model_dump(mode="json")),
                    config,
                    context=deps,
                    durability="sync",
                )
                snapshot = await self._graph.aget_state(config)
        applied = snapshot.values.get("review")
        if snapshot.next or not isinstance(applied, ReviewDecision):
            raise unexpected()
        if applied.version_id != review.version_id:
            raise PlanningFailed("version_not_reviewable", "This plan can't be reviewed now.")
        return WorkflowResult(version_id=applied.version_id, decision=applied.decision)


def unexpected() -> PlanningFailed:
    return PlanningFailed("internal_error", "Something went wrong while planning. Try again.")


def waiting_for_review(snapshot: StateSnapshot) -> bool:
    return snapshot.next == (REVIEW_NODE,) and any(t.interrupts for t in snapshot.tasks)


def result_of(state: dict[str, Any]) -> WorkflowResult:
    """The version the finished graph saved."""
    saved = state.get("saved")
    if not isinstance(saved, Saved):  # a thread that ended before T-125's node existed
        raise unexpected()
    return WorkflowResult(version_id=saved.version_id)
