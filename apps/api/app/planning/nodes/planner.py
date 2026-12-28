"""Planner (§10.2, §10.3, §10.5, T-123, T-124): the one LLM node (PLAN-03) → `draft`.

1. Build the request (app/planning/prompt.py): capped candidates, scrubbed notes, an
   exact field allowlist (PLAN-16). The first attempt plans every day. A revision
   re-plans only the days the critic sent back, with its issues as structured input,
   and keeps the other days (§10.5).
2. Ask the model through the structured-output helper (T-118): the answer must match
   `PlannerAnswer`, and every `place_id` must be one the request offered (PLAN-04).
   A failing answer gets one repair call that names the problems by path.
3. Merge the answer into the draft: a day number the request didn't ask for, or a
   second copy of one, is dropped (the critic then reports a missing day).

At most 3 attempts (§10.5), so at most 6 calls. An answer that breaks the schema even
after its repair uses up an attempt (§17); only when no attempt has produced a draft
does the job fail `llm_invalid_output` (E25). A failed revision keeps the earlier draft.
A model that can't be reached fails the job `llm_unavailable` at once (E30).
"""

from langgraph.runtime import Runtime

from app.llm.base import GenerateOptions, LlmError
from app.llm.calls import CallContext
from app.llm.structured import Structured, generate_validated
from app.planning.deps import PlanDeps, step
from app.planning.prompt import planner_request
from app.planning.rules import MAX_ATTEMPTS
from app.planning.state import (
    Attempts,
    Draft,
    DraftDay,
    PlannedDay,
    PlannedStop,
    PlannerAnswer,
    PlanState,
    Regeneration,
)
from app.planning.workflow import PlanningFailed

NODE = "planner"
OPTIONS = GenerateOptions(temperature=0.2, schema_name="itinerary_draft")  # low (§10.5)


async def planner(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    before = state.get("attempts")
    attempt = before.made + 1 if before else 1
    invalid = before.invalid if before else 0
    draft = state.get("draft")
    critique = state.get("issues")
    revise = critique.replan if draft is not None and critique is not None else None
    regen = state.get("regeneration")
    if regen is not None and draft is None:  # a regeneration's first request: its days only
        ensure_pins_known(state, regen)
        revise = regen.targets
    request = planner_request(state, revise=revise)

    result: Structured[PlannerAnswer] | None = None
    async with step(deps, NODE, "Drafting your itinerary"):
        try:
            result = await generate_validated(
                deps.services.llm,
                request.messages(),
                PlannerAnswer,
                context=CallContext(node=NODE, job_id=deps.job.job_id, attempt=attempt),
                options=OPTIONS,
                output_schema=request.output_schema(),
                validation_context=request.validation_context(),
            )
        except LlmError as error:
            # Transport failures end the job. An invalid answer uses up this attempt,
            # unless it was the last chance to produce any draft at all.
            if error.code != "llm_invalid_output" or (attempt == MAX_ATTEMPTS and draft is None):
                raise

    if result is None:
        attempts = Attempts(made=attempt, invalid=invalid + 1, last_ok=False)
        if attempt < MAX_ATTEMPTS:
            message = "The draft didn't come out right; trying again"
            await deps.job.progress.node("retrying", NODE, message, _data(attempts))
        else:
            message = "Couldn't improve the draft; keeping the last one"
            await deps.job.progress.node("completed", NODE, message, _data(attempts))
        return {"attempts": attempts}

    wanted = revise or [d.day for d in request.payload.days]
    base = (
        draft
        if draft is not None or regen is None
        else Draft(days=regen.draft, attempt=1, repaired=False, provider="", model="")
    )
    merged = merge(base, result.value.days, wanted, attempt)
    if regen is not None:
        merged = with_pins(merged, regen)
    usage = result.usage[-1]
    new = Draft(
        days=merged,
        attempt=attempt,
        repaired=result.repaired,
        provider=usage.provider,
        model=usage.model,
    )
    attempts = Attempts(made=attempt, invalid=invalid, last_ok=True)
    stops = sum(len(d.slots) for d in new.days)
    # The planning screen's wording (§S6): the attempt number shows on revisions.
    message = "Draft ready" if attempt == 1 else f"Draft ready (attempt {attempt})"
    data = {**_data(attempts), "days": len(new.days), "stops": stops, "repaired": new.repaired}
    if revise:
        data["revised"] = revise
    await deps.job.progress.node("completed", NODE, message, data)
    return {"draft": new, "attempts": attempts}


def merge(
    draft: Draft | None, answer: list[DraftDay], wanted: list[int], attempt: int
) -> list[PlannedDay]:
    """The answer's days that were asked for (first copy of each), replacing those
    days in the draft; the draft's other days stay. In day order."""
    days = {d.day: d for d in draft.days} if draft else {}
    taken: set[int] = set()
    for day in answer:
        if day.day in wanted and day.day not in taken:
            taken.add(day.day)
            days[day.day] = PlannedDay(
                day=day.day,
                title=day.title,
                slots=[PlannedStop(**s.model_dump()) for s in day.slots],
                attempt=attempt,
            )
    return [days[n] for n in sorted(days)]


PIN_GONE = (
    "A pinned stop on this day is no longer in the map data, so the day can't be planned "
    "again. Unpin it and try again."
)


def ensure_pins_known(state: PlanState, regen: Regeneration) -> None:
    """Every pinned stop is still a candidate: the critic and the save step need its data."""
    found = state["candidates"]
    known = {c.id for c in [*found.attractions, *found.food]}
    if any(p.place_id not in known for p in regen.pinned):
        raise PlanningFailed("pinned_place_unavailable", PIN_GONE)


def with_pins(days: list[PlannedDay], regen: Regeneration) -> list[PlannedDay]:
    """Each regenerated day with its pinned stops, as they were (PLAN-09), in time
    order. The model was told to leave them out; a copy it added anyway is dropped."""
    everywhere = {p.place_id for p in regen.pinned}
    result = []
    for day in days:
        if day.day in regen.targets:
            others = [s for s in day.slots if s.place_id not in everywhere]
            slots = sorted([*others, *regen.pins.get(day.day, [])], key=lambda s: s.start)
            day = day.model_copy(update={"slots": slots})
        result.append(day)
    return result


def _data(attempts: Attempts) -> dict[str, object]:
    return {"attempt": attempts.made, "invalid": attempts.invalid}
