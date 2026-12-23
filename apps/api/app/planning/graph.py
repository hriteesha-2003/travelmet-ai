"""The planning graph (§10.1, PLAN-02) and the workflow the worker runs (§13.1).

    load_context → research_places → fetch_weather ∥ estimate_costs → cluster_days
        → planner ⇄ validate → save_version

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

Node names are the stage names the planning screen shows (§S6). Human review (T-130)
will interrupt after `save_version`.
"""

import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langsmith import tracing_context

from app.planning.deps import PlanDeps, Services
from app.planning.nodes.clusters import cluster_days
from app.planning.nodes.context import load_context
from app.planning.nodes.costs import estimate_costs
from app.planning.nodes.planner import planner
from app.planning.nodes.research import research_places
from app.planning.nodes.save import save_version
from app.planning.nodes.validate import validate
from app.planning.nodes.weather import fetch_weather
from app.planning.rules import MAX_ATTEMPTS
from app.planning.state import PlanState, Saved
from app.planning.workflow import JobContext, PlanningFailed, WorkflowResult

logger = logging.getLogger(__name__)

Graph = CompiledStateGraph[PlanState, PlanDeps, PlanState, PlanState]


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
    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "research_places")
    # Weather and costs run in parallel (§10.2); costs need the candidates' ids.
    graph.add_edge("research_places", "fetch_weather")
    graph.add_edge("research_places", "estimate_costs")
    graph.add_edge(["fetch_weather", "estimate_costs"], "cluster_days")  # after both
    graph.add_edge("cluster_days", "planner")
    graph.add_conditional_edges("planner", after_planner, ["validate", "planner", "save_version"])
    graph.add_conditional_edges("validate", after_validate, ["planner", "save_version"])
    graph.add_edge("save_version", END)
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
            if saved.next:  # a run that stopped part-way: carry on from its checkpoint
                logger.info("graph_resumed", extra={"job_id": job.job_id, "next": list(saved.next)})
                state = await self._graph.ainvoke(None, config, context=deps, durability="sync")
            elif saved.values:  # it finished before the worker stopped: use what it made
                state = saved.values
            else:
                state = await self._graph.ainvoke({}, config, context=deps, durability="sync")
        return result_of(state)


def result_of(state: dict[str, Any]) -> WorkflowResult:
    """The version the finished graph saved."""
    saved = state.get("saved")
    if not isinstance(saved, Saved):  # a thread that ended before T-125's node existed
        raise PlanningFailed("internal_error", "Something went wrong while planning. Try again.")
    return WorkflowResult(version_id=saved.version_id)
