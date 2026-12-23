"""Planner (§10.2, §10.3, T-123): the one LLM node (PLAN-03) → `draft`.

1. Build the request from the clusters, weather and costs (app/planning/prompt.py):
   capped candidates, scrubbed notes, an exact field allowlist (PLAN-16).
2. Ask the model through the structured-output helper (T-118): the answer must match
   `PlannerAnswer`, and every `place_id` must be one the request offered (PLAN-04).
   A failing answer gets one repair call that names the problems by path.
3. Store the answer and how it was made. Every call is recorded in `llm_calls`.

A model that can't be reached fails the job `llm_unavailable`, and an answer that
fails twice fails it `llm_invalid_output` (§17); `step` reports either on the
stage row. Revisions, attempts 2 and 3, arrive with the critic in T-124.
"""

from langgraph.runtime import Runtime

from app.llm.base import GenerateOptions
from app.llm.calls import CallContext
from app.llm.structured import generate_validated
from app.planning.deps import PlanDeps, step
from app.planning.prompt import planner_request
from app.planning.state import Draft, PlannerAnswer, PlanState

NODE = "planner"
ATTEMPT = 1  # the first Planner attempt; T-124's revisions count up to 3 (§10.5)
OPTIONS = GenerateOptions(temperature=0.2, schema_name="itinerary_draft")  # low (§10.5)


async def planner(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    request = planner_request(state)
    async with step(deps, NODE, "Drafting your itinerary"):
        result = await generate_validated(
            deps.services.llm,
            request.messages(),
            PlannerAnswer,
            context=CallContext(node=NODE, job_id=deps.job.job_id, attempt=ATTEMPT),
            options=OPTIONS,
            output_schema=request.output_schema(),
            validation_context=request.validation_context(),
        )
    usage = result.usage[-1]
    draft = Draft(
        days=result.value.days,
        attempt=ATTEMPT,
        repaired=result.repaired,
        provider=usage.provider,
        model=usage.model,
    )
    stops = sum(len(d.slots) for d in draft.days)
    await deps.job.progress.node(
        "completed",
        NODE,
        "Draft ready",  # the planning screen's wording (§S6)
        {"attempt": ATTEMPT, "days": len(draft.days), "stops": stops, "repaired": draft.repaired},
    )
    return {"draft": draft}
