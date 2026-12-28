"""Human review and apply decision (§10.2, §10.6, PLAN-13, T-130).

`human_review` interrupts the graph after the version is saved: the state is
checkpointed, the generation job ends `succeeded` with `job.awaiting_review`, and the
worker is free. `POST /versions/{vid}/review` queues a `resume_review` job, which
resumes the thread with the decision (`Command(resume=…)`). LangGraph then runs
`human_review` again from its start, and `interrupt` returns the decision.

So `human_review` writes no events: they would be written again on resume. A
generation job that arq runs again while the thread waits just interrupts again.

`apply_decision` changes the version and the trip (app/planning/review.py).
"""

from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.planning.deps import PlanDeps, step
from app.planning.review import apply_review
from app.planning.state import PlanState, ReviewDecision
from app.planning.workflow import PlanningFailed

REVIEW_NODE = "human_review"
APPLY_NODE = "apply_decision"
OUTCOME = {"approve": "Plan approved", "reject": "Plan rejected"}


async def human_review(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    saved = state["saved"]
    answer: Any = interrupt({"version_id": saved.version_id, "status": saved.status})
    review = ReviewDecision.model_validate(answer)
    if review.version_id != saved.version_id:
        raise PlanningFailed("version_not_reviewable", "This plan can't be reviewed now.")
    return {"review": review}


async def apply_decision(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    review = state["review"]
    async with step(deps, APPLY_NODE, "Recording your decision"):
        outcome = await apply_review(deps.services, deps.job, review)
    await deps.job.progress.node(
        "completed",
        APPLY_NODE,
        OUTCOME[review.decision],
        {
            "version_id": review.version_id,
            "decision": review.decision,
            "version_status": outcome.version_status,
            "trip_status": outcome.trip_status,
        },
    )
    return {"outcome": outcome}
