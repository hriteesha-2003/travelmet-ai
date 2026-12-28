"""Revision routing through the real graph (T-124, §10.5, §17 E13/E25, PLAN-08).

planner ⇄ validate: days with critical issues go back to the Planner, at most 3
attempts in all (so at most 2 revisions, 6 LLM calls). An answer that breaks the
schema even after its repair uses up an attempt. A revision re-plans only the days
with critical issues; the job fails `llm_invalid_output` only when no attempt gave a
draft (E25).
"""

import asyncio
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langsmith import tracing_context

from app.llm.base import LlmError
from app.planning.checkpointer import state_serializer
from app.planning.graph import build_graph
from app.planning.state import Attempts, PlanState
from tests.unit.planning_fakes import (
    GOOD,
    Answer,
    FakePlaces,
    FakePlanner,
    World,
    enough_places,
    places_result,
    trip_doc,
)
from tests.unit.test_planning_planner import DAY_KEYS, RULES, TRIP

ISSUE = {"day", "check", "message"}


def plan(world: World) -> PlanState:
    """Every node, as the worker runs them; the state the graph ends with."""
    graph = build_graph().compile(checkpointer=InMemorySaver(serde=state_serializer()))
    config: RunnableConfig = {"configurable": {"thread_id": world.thread_id}}

    async def run() -> Any:
        with tracing_context(enabled=False):
            return await graph.ainvoke({}, config, context=world.deps(), durability="sync")

    return asyncio.run(run())  # type: ignore[no-any-return]


def without_day_3(answer: Answer) -> Answer:
    return {"days": [d for d in answer["days"] if d["day"] != 3]}


def used(state: PlanState, *days: int) -> set[str]:
    return {s.place_id for d in state["draft"].days if d.day in days for s in d.slots}


def test_a_missing_day_is_replanned_alone() -> None:
    world = World(planner=FakePlanner(without_day_3, GOOD))
    state = plan(world)

    first, second = world.planner.payloads()
    assert [d["day"] for d in first["days"]] == [1, 2, 3]
    # The revision asks for day 3 only, says why, and offers nothing days 1-2 use.
    assert set(second) == {"trip", "rules", "days", "issues"}
    assert set(second["trip"]) == TRIP and set(second["rules"]) == RULES
    (day,) = second["days"]
    assert day["day"] == 3 and set(day) == DAY_KEYS - {"suggested"}
    assert second["issues"] == [
        {"day": 3, "check": "consistency", "message": "Day 3 is missing from the plan"}
    ]
    assert all(set(issue) == ISSUE for issue in second["issues"])
    offered = {p["id"] for p in [*day["candidates"], *day["meal_candidates"]]}
    assert not offered & used(state, 1, 2)

    draft = state["draft"]
    assert [(d.day, d.attempt) for d in draft.days] == [(1, 1), (2, 1), (3, 2)]
    assert draft.attempt == 2
    assert state["attempts"] == Attempts(made=2, invalid=0, last_ok=True)
    assert state["issues"].replan == []
    planner_done = [e.message for e in world.progress.of("planner") if e.event == "completed"]
    assert planner_done == ["Draft ready", "Draft ready (attempt 2)"]


def test_there_are_at_most_two_revisions() -> None:
    """Every sight is closed on Saturdays, and day 3 is a Saturday: no revision helps."""
    weekdays = [
        p.model_copy(update={"tags": {**p.tags, "opening_hours": "Mo-Fr 09:00-18:00"}})
        if p.category == "attraction"
        else p
        for p in enough_places()
    ]
    world = World(places=FakePlaces(places_result(weekdays)))
    state = plan(world)

    assert [[d["day"] for d in p["days"]] for p in world.planner.payloads()] == [
        [1, 2, 3],
        [3],
        [3],
    ]
    assert state["attempts"].made == 3
    # The plan goes on with its issues, for the user to see (§10.5).
    closed = [f for f in state["issues"].findings if f.severity == "critical"]
    assert closed and {(f.check, f.day) for f in closed} == {("opening_hours", 3)}
    assert state["issues"].replan == [3]


def test_an_invalid_answer_uses_up_an_attempt() -> None:
    world = World(planner=FakePlanner("not json", "still not json", GOOD))
    state = plan(world)

    assert len(world.planner.requests) == 3
    assert state["attempts"] == Attempts(made=2, invalid=1, last_ok=True)
    assert state["draft"].attempt == 2
    assert [c.attempt for c in world.llm_calls.calls] == [1, 1, 2]
    retry = next(e for e in world.progress.of("planner") if e.event == "retrying")
    assert retry.message == "The draft didn't come out right; trying again"


def test_no_draft_after_three_attempts_fails_the_job() -> None:
    """E25: six calls, the answer and its repair for each attempt, all malformed."""
    world = World(planner=FakePlanner(*["x"] * 6))

    with pytest.raises(LlmError) as failure:
        plan(world)

    assert failure.value.code == "llm_invalid_output"
    assert [c.attempt for c in world.llm_calls.calls] == [1, 1, 2, 2, 3, 3]
    assert [c.kind for c in world.llm_calls.calls] == ["generate", "repair"] * 3


def test_a_revision_that_fails_keeps_the_last_draft() -> None:
    world = World(planner=FakePlanner(without_day_3, *["x"] * 4))
    state = plan(world)

    assert len(world.planner.requests) == 5
    draft = state["draft"]
    assert (draft.attempt, [d.day for d in draft.days]) == (1, [1, 2])
    assert state["attempts"] == Attempts(made=3, invalid=2, last_ok=False)
    assert state["issues"].replan == [3]  # still there, for the user to see
    last = world.progress.of("planner")[-1]
    assert (last.event, last.message) == (
        "completed",
        "Couldn't improve the draft; keeping the last one",
    )


def test_a_budget_below_the_tiers_minimum_is_not_revised() -> None:
    """E13: re-planning can't make the stay cheaper; the plan says so instead."""
    world = World(trip=trip_doc(budget={"amount_minor": 1_000_000, "currency": "INR"}))
    state = plan(world)

    assert len(world.planner.requests) == 1
    (budget,) = [f for f in state["issues"].findings if f.check == "budget"]
    assert budget.severity == "critical" and budget.day is None
    assert budget.message.startswith("Even with free sights and no fares, this trip costs about")
    assert state["issues"].replan == []
