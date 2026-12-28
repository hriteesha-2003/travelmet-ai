"""Edits to one activity: time, note, pin, remove (T-202), move (T-203) and replace
(T-204). ITIN-04, ITIN-05, BUD-04.

Each edit is a `content` function for `apply_change` (ADR 0043), so it is made in place
on a version under review and as a new version otherwise. After the edit, the day's
legs and the budget are worked out again in code (app/planning/recost.py): no LLM.

The critic's other checks (opening hours, travel time, meals) need the research the
planner had, which a version doesn't keep. They are not run again. The edited version
says so in an `info` issue, and the over-budget check is redone with the new total.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.core.db import Document
from app.core.errors import AppError
from app.modules.destinations.dataset import Dataset
from app.modules.itinerary.alternatives import nearby, replacement
from app.modules.itinerary.changes import Content
from app.modules.itinerary.schemas import (
    Activity,
    Alternative,
    CandidatePool,
    ClockTime,
    Day,
    ItineraryVersion,
)
from app.planning.critic import slot_of
from app.planning.recost import TripFacts, recost, relink

NOT_RECHECKED = (
    "Changed by hand: the budget and travel between stops were worked out again; "
    "opening hours and meal times were not checked again."
)


class _Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version's `revision` the edit was made on (409 `version_changed` if stale).
    revision: int = Field(ge=0)


class UpdateActivity(_Edit):
    action: Literal["update"]
    start: ClockTime | None = None
    note: str | None = Field(default=None, max_length=300)  # "" clears it
    pinned: bool | None = None


class RemoveActivity(_Edit):
    action: Literal["remove"]


class MoveActivity(_Edit):
    """T-203: put the stop at `index` (from 0) in day `day`, the same day or another."""

    action: Literal["move"]
    day: int = Field(ge=1, le=14)
    index: int = Field(ge=0, le=20)


class ReplaceActivity(_Edit):
    """T-204: put one of the stop's 3 nearby candidates in its place (ITIN-05)."""

    action: Literal["replace"]
    place_id: str = Field(min_length=1, max_length=100)


Edit = UpdateActivity | RemoveActivity | MoveActivity | ReplaceActivity
ActivityEdit = Annotated[Edit, Field(discriminator="action")]

# Scheduling only, never shown as a fact: a stop with no known visit length is given
# an hour when the stops after it are pushed back (ADR 0044).
UNKNOWN_VISIT_MIN = 60
ROUND_TO_MIN = 5


def not_found_activity() -> AppError:
    return AppError(404, "activity_not_found", "That stop isn't in this plan.")


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def edit_content(
    edit: Edit,
    activity_id: str,
    trip: Document,
    dataset: Dataset | None,
    now: datetime,
    pool: CandidatePool | None = None,
) -> Content:
    """The new days, budget and issues for one edit of `activity_id`."""

    def content(source: Document) -> Document:
        version = ItineraryVersion.model_validate({k: v for k, v in source.items() if k != "_id"})
        where = next(
            ((d, i) for d, day in enumerate(version.days) for i, s in enumerate(day.slots)
             if s.id == activity_id),
            None,
        )  # fmt: skip
        if where is None:
            raise not_found_activity()
        d, i = where
        facts = TripFacts.of(trip)
        days = list(version.days)
        if isinstance(edit, MoveActivity):
            days = _moved(days, d, i, edit, facts)
        elif isinstance(edit, ReplaceActivity):
            before = days[d]
            slots = list(before.slots)
            slots[i] = _replacement(version, slots[i], edit.place_id, pool)
            days[d] = relink(before.model_copy(update={"slots": slots}), before, facts.transport)
        else:
            before = days[d]
            days[d] = relink(_edited(before, i, edit), before, facts.transport)
        edited = version.model_copy(update={"days": days})
        budget = version.budget
        priced = dataset is not None or facts.cost_assumptions or version.web_rates
        if budget is not None and priced:
            budget = recost(edited, facts, dataset, now)  # T-214: or their own estimates
        return {
            "days": [day.model_dump(mode="json") for day in days],
            "budget": budget.model_dump(mode="json") if budget is not None else None,
            "issues": _issues(version, budget),
        }

    return content


def _replacement(
    version: ItineraryVersion, stop: Activity, place_id: str, pool: CandidatePool | None
) -> Activity:
    """The candidate, if it is one of the 3 the stop is offered (alternatives come from
    candidates only)."""
    if pool is None:
        raise AppError(409, "no_candidates_kept", "There are no other places saved for this plan.")
    offered = {c.place.id: c for c in nearby(version, pool, stop)}
    chosen = offered.get(place_id)
    if chosen is None:
        raise AppError(422, "not_a_candidate", "That place isn't one of the alternatives.")
    alt = Alternative.model_validate(chosen.model_dump(exclude={"distance_m"}))
    return replacement(stop, alt, pool, f"act_r{uuid4().hex[:10]}")


def _edited(day: Day, i: int, edit: UpdateActivity | RemoveActivity) -> Day:
    slots = list(day.slots)
    if isinstance(edit, RemoveActivity):
        del slots[i]
    else:
        changes: Document = {}
        if edit.start is not None:
            changes |= {"start": edit.start, "slot": slot_of(_minutes(edit.start))}
        if edit.note is not None:
            changes["note"] = edit.note.strip() or None
        if edit.pinned is not None:
            changes["pinned"] = edit.pinned
        slots[i] = slots[i].model_copy(update=changes)
        slots.sort(key=lambda s: _minutes(s.start))  # a day reads in time order
    return day.model_copy(update={"slots": slots})


def _moved(days: list[Day], d: int, i: int, edit: MoveActivity, facts: TripFacts) -> list[Day]:
    """The stop taken out of day `d` and put at `edit.index` of day `edit.day`.

    The user's order is kept. The stop starts when the one before it ends plus the
    travel between them (its own start if it is first), and later stops move back
    only as far as they must. 409 `day_too_full` if that runs past midnight.
    """
    t = next((n for n, day in enumerate(days) if day.day == edit.day), None)
    if t is None:
        raise AppError(422, "invalid_day", "That day isn't in this plan.")
    before = {n: days[n] for n in {d, t}}
    out = list(days)
    stop = days[d].slots[i]
    source = [s for s in days[d].slots if s.id != stop.id]
    if t == d:
        target = source
    else:
        out[d] = relink(days[d].model_copy(update={"slots": source}), days[d], facts.transport)
        target = list(days[t].slots)
    index = min(edit.index, len(target))
    target.insert(index, stop)
    day = relink(days[t].model_copy(update={"slots": target}), before[t], facts.transport)
    out[t] = day.model_copy(update={"slots": _scheduled(day.slots, index)})
    return out


def _scheduled(slots: list[Activity], moved: int) -> list[Activity]:
    """Start times from the moved stop on, each no earlier than the previous end."""
    result = list(slots[:moved])
    for k in range(moved, len(slots)):
        stop = slots[k]
        start = _minutes(stop.start)
        if result:
            prev = result[-1]
            visit = prev.duration_min.value
            travel = stop.leg_from_previous.min.value if stop.leg_from_previous else 0
            free = _minutes(prev.start) + (visit if visit is not None else UNKNOWN_VISIT_MIN)
            earliest = -(-(free + (travel or 0)) // ROUND_TO_MIN) * ROUND_TO_MIN
            start = earliest if k == moved else max(start, earliest)
        if start >= 24 * 60:
            raise AppError(409, "day_too_full", "That day has no room for this stop.")
        clock = f"{start // 60:02d}:{start % 60:02d}"
        result.append(stop.model_copy(update={"start": clock, "slot": slot_of(start)}))
    return result


def _issues(version: ItineraryVersion, budget: object) -> list[Document]:
    """The version's issues, with the budget check redone and a note that the others
    weren't."""
    kept = [
        i.model_dump(mode="json")
        for i in version.issues
        if i.check != "budget" and i.message != NOT_RECHECKED
    ]
    remaining = getattr(budget, "remaining_minor", None)
    if remaining is not None and remaining < 0:
        kept.append(
            {
                "check": "budget",
                "severity": "critical",
                "day": None,
                "message": "After your changes the typical cost is over the trip's budget.",
            }
        )
    kept.append({"check": "consistency", "severity": "info", "day": None, "message": NOT_RECHECKED})
    return kept
