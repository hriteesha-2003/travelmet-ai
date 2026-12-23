"""Validate + auto-fix (§10.2, §10.4, PLAN-06, PLAN-14, T-124) → `issues`, fixed `draft`.

Runs the deterministic critic (app/planning/critic.py) on the whole draft. Never calls
an external service, so it cannot fail on I/O (§10.2). The graph then sends the days
with critical issues back to the Planner while attempts remain (§10.5), or goes on
with the issues listed, never as a clean success (PLAN-08).
"""

from langgraph.runtime import Runtime

from app.planning.critic import Facts, review
from app.planning.deps import PlanDeps, step
from app.planning.prompt import planner_request
from app.planning.state import PlanState
from app.planning.travel import Travel

NODE = "validate"


async def validate(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    async with step(deps, NODE, "Checking budget, timing and routes"):
        draft, critique = review(state["draft"], facts_of(state))
    fixed = len(critique.fixes)
    severities = [f.severity for f in critique.findings]
    await deps.job.progress.node(
        "completed",
        NODE,
        # The planning screen's wording (§S6).
        f"{fixed} {'issue' if fixed == 1 else 'issues'} fixed automatically",
        {
            "fixed": fixed,
            "critical": severities.count("critical"),
            "warnings": severities.count("warning"),
            "info": severities.count("info"),
            "replan": critique.replan,
        },
    )
    return {"draft": draft, "issues": critique}


def facts_of(state: PlanState) -> Facts:
    context, candidates, clusters = state["context"], state["candidates"], state["clusters"]
    places = {c.id: c for c in [*candidates.attractions, *candidates.food]}
    return Facts(
        context=context,
        places=places,
        offered=planner_request(state).offered,  # what the first request offered
        sights_by_day={d.day: d.attractions for d in clusters.days},
        food_by_day={d.day: d.food for d in clusters.days},
        costs=state["costs"],
        travel=Travel(clusters, places, context.transport),
    )
