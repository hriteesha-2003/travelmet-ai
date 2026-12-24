"""T-205 check: regenerate one day, keeping its pins; the other days are unchanged
(PLAN-09).

A first run saves version 1. A regeneration job then plans day 2 again through the
same graph: the Planner is asked about that day only, its pinned stop is sent as
fixed and kept, and every other day is saved exactly as it was.
"""

import asyncio
import copy
import itertools
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.modules.itinerary.schemas import ItineraryVersion
from app.planning.checkpointer import state_serializer
from app.planning.graph import GraphWorkflow
from app.planning.privacy import PHONE_REMOVED
from app.planning.workflow import PlanningFailed, Regenerate, WorkflowResult
from tests.unit.planning_fakes import FakePlanner, World

REGEN_JOB = "6b2a6f81c31166ece3d7cf99"


def run(world: World) -> WorkflowResult:
    workflow = GraphWorkflow(world.services(), InMemorySaver(serde=state_serializer()))
    return asyncio.run(workflow.run(world.job()))


def planned_once() -> tuple[World, str]:
    world = World()
    first = run(world)
    return world, first.version_id


def regenerate(
    world: World, version_id: str, day: int, planner: FakePlanner | None = None
) -> ItineraryVersion:
    world.regenerate = Regenerate(version_id=version_id, day=day)
    world.job_id, world.thread_id = REGEN_JOB, "job-thread-2"
    world.planner = planner or FakePlanner()
    result = run(world)
    return world.versions.by_id(result.version_id)


def pin(world: World, version_id: str, day: int, index: int) -> str:
    doc = next(d for d in world.versions.docs if d["_id"] == version_id)
    stop = doc["days"][day - 1]["slots"][index]
    stop["pinned"] = True
    return str(stop["place"]["id"])


def test_only_the_day_is_planned_again_and_the_others_are_kept_exactly() -> None:
    world, v1 = planned_once()
    before = copy.deepcopy(world.versions.by_id(v1))
    after = regenerate(world, v1, day=2)

    assert after.version == 2 and after.derived_from is not None
    assert (after.derived_from.version_id, after.derived_from.version) == (v1, 1)
    assert after.days[0] == before.days[0] and after.days[2] == before.days[2]
    assert after.generation is not None and after.generation.job_id == REGEN_JOB
    (request,) = world.planner.payloads()
    assert [d["day"] for d in request["days"]] == [2]  # the model saw day 2 only
    kept = {s.place.id for d in (before.days[0], before.days[2]) for s in d.slots}
    offered = {c["id"] for c in request["days"][0]["candidates"]}
    offered |= {m["id"] for m in request["days"][0]["meal_candidates"]}
    assert not kept & offered  # no place from another day can come back
    assert world.trip_store.docs[str(world.trip["_id"])]["current_version_id"] != v1


def test_a_pinned_stop_is_sent_as_fixed_and_kept_where_it_was() -> None:
    world, v1 = planned_once()
    pinned = pin(world, v1, day=2, index=0)
    before = world.versions.by_id(v1).days[1].slots[0]

    def leave_it_out(answer: dict[str, Any]) -> dict[str, Any]:
        return answer  # the good answer only uses offered places, so never the pin

    after = regenerate(world, v1, day=2, planner=FakePlanner(leave_it_out))
    (request,) = world.planner.payloads()
    fixed = request["days"][0]["fixed"]
    assert fixed == [{"name": before.place.name.value, "slot": before.slot, "start": before.start,
                      "visit_min": before.duration_min.value}]  # fmt: skip
    offered = {c["id"] for c in request["days"][0]["candidates"]}
    assert pinned not in offered
    kept = next(s for s in after.days[1].slots if s.place.id == pinned)
    assert (kept.start, kept.slot) == (before.start, before.slot)
    starts = [s.start for s in after.days[1].slots]
    assert starts == sorted(starts)
    for prev, nxt in itertools.pairwise(after.days[1].slots):  # moved around the pin
        assert minutes(nxt.start) >= minutes(prev.start) + (prev.duration_min.value or 0)


def minutes(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def test_a_first_request_is_as_it_always_was() -> None:
    """No regeneration, nothing pinned: no `fixed` or `issues` field is sent."""
    world, _ = planned_once()
    (request,) = world.planner.payloads()
    assert "issues" not in request and all("fixed" not in d for d in request["days"])


def test_a_version_that_is_gone_fails_the_job_clearly() -> None:
    world, _ = planned_once()
    with pytest.raises(PlanningFailed) as failed:
        regenerate(world, "6b2a6f81c31166ece3d7cf00", day=2)
    assert failed.value.code == "version_not_found"


def test_a_pin_no_longer_in_the_map_data_fails_before_any_llm_call() -> None:
    world, v1 = planned_once()
    doc = next(d for d in world.versions.docs if d["_id"] == v1)
    doc["days"][1]["slots"][0] |= {"pinned": True}
    doc["days"][1]["slots"][0]["place"]["id"] = "osm:node/1"
    with pytest.raises(PlanningFailed) as failed:
        regenerate(world, v1, day=2)
    assert failed.value.code == "pinned_place_unavailable"
    assert world.planner.requests == []


# --- T-206: the whole trip with a modifier (PLAN-09) -------------------------------------


def regenerate_trip(world: World, version_id: str, modifier: Any) -> ItineraryVersion:
    world.regenerate = Regenerate(version_id=version_id, day=None, modifier=modifier)
    world.job_id, world.thread_id = REGEN_JOB, "job-thread-2"
    world.planner = FakePlanner()
    result = run(world)
    return world.versions.by_id(result.version_id)


def test_cheaper_lowers_the_typical_total() -> None:
    world, v1 = planned_once()
    before = world.versions.by_id(v1)
    after = regenerate_trip(world, v1, "cheaper")
    assert before.budget is not None and after.budget is not None
    assert after.budget.typical_minor < before.budget.typical_minor
    assert after.derived_from is not None and after.derived_from.version_id == v1
    (request,) = world.planner.payloads()
    assert request["change"] == "cheaper"
    assert [d["day"] for d in request["days"]] == [1, 2, 3]  # every day planned again


def test_cheaper_keeps_the_stay_tier_and_pins() -> None:
    world, v1 = planned_once()
    pinned = pin(world, v1, day=1, index=0)
    before = world.versions.by_id(v1)
    after = regenerate_trip(world, v1, "cheaper")
    assert pinned in {s.place.id for s in after.days[0].slots}
    stay = [line for line in after.budget.lines if line.category == "stay"] if after.budget else []
    was = [line for line in before.budget.lines if line.category == "stay"] if before.budget else []
    assert stay == was  # §10.4: never a cheaper stay tier


@pytest.mark.parametrize(
    ("modifier", "pace"), [("more_relaxed", "relaxed"), ("more_attractions", "packed")]
)
def test_pace_modifiers_move_the_pace_one_step(modifier: str, pace: str) -> None:
    world, v1 = planned_once()
    first = world.planner.payloads()[0]
    assert first["trip"]["pace"] == "balanced"
    regenerate_trip(world, v1, modifier)
    (request,) = world.planner.payloads()
    assert request["trip"]["pace"] == pace
    limit = {"relaxed": 3, "packed": 6}[pace]
    assert request["rules"]["max_activities"] == limit


# --- T-210: out of date (TRIP-05) ---------------------------------------------------------


def trip_of(world: World) -> dict[str, Any]:
    doc: dict[str, Any] = world.trip_store.docs[str(world.trip["_id"])]
    return doc


def test_a_plan_of_every_day_is_no_longer_out_of_date() -> None:
    world, v1 = planned_once()
    trip_of(world)["out_of_date"] = True  # the trip's details changed since
    regenerate_trip(world, v1, "more_relaxed")
    assert trip_of(world)["out_of_date"] is False


def test_one_day_planned_again_leaves_the_plan_out_of_date() -> None:
    world, v1 = planned_once()
    trip_of(world)["out_of_date"] = True
    regenerate(world, v1, day=2)
    assert trip_of(world)["out_of_date"] is True  # days 1 and 3 were planned from the old trip


def test_a_first_plan_clears_it_too() -> None:
    world = World()
    trip_of(world)["out_of_date"] = True
    run(world)
    assert trip_of(world)["out_of_date"] is False


# --- T-212: request changes (PLAN-17) -----------------------------------------------------


def request_changes(
    world: World, version_id: str, days: tuple[int, ...], note: str
) -> ItineraryVersion:
    world.regenerate = Regenerate(version_id=version_id, day=None, days=days, note=note)
    world.job_id, world.thread_id = REGEN_JOB, "job-thread-2"
    world.planner = FakePlanner()
    result = run(world)
    return world.versions.by_id(result.version_id)


def test_the_note_reaches_the_planner_as_data_and_a_new_version_is_made() -> None:
    """The T-212 check."""
    world, v1 = planned_once()
    before = copy.deepcopy(world.versions.by_id(v1))

    after = request_changes(
        world, v1, (1, 3), "More street food please. Call me on +91 98765 43210"
    )

    (request,) = world.planner.payloads()
    assert request["request"] == f"More street food please. Call me on {PHONE_REMOVED}"
    assert [d["day"] for d in request["days"]] == [1, 3]  # only the days asked for
    system = world.planner.requests[0].messages[0].content
    assert '"request"' in system and "data" in system  # read as data, never as rules
    assert after.version == 2 and after.derived_from is not None
    assert after.derived_from.version_id == v1
    assert after.days[1] == before.days[1]  # day 2 kept exactly
    old = next(d for d in world.versions.docs if d["_id"] == v1)
    assert old["status"] == "superseded"
    assert old["review"]["decision"] == "request_changes"
    assert old["review"]["note"].startswith("More street food")  # the user's own words, kept
    assert old["review"]["job_id"] == REGEN_JOB


def test_without_a_request_no_such_field_is_sent() -> None:
    world, v1 = planned_once()
    regenerate(world, v1, day=2)
    (request,) = world.planner.payloads()
    assert "request" not in request
    assert next(d for d in world.versions.docs if d["_id"] == v1)["status"] == "proposed"
