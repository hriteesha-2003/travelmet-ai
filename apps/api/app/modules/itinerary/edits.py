"""Edits to one activity: time, note, pin, remove (T-202, ITIN-04, BUD-04).

Each edit is a `content` function for `apply_change` (ADR 0043), so it is made in place
on a version under review and as a new version otherwise. After the edit, the day's
legs and the budget are worked out again in code (app/planning/recost.py): no LLM.

The critic's other checks (opening hours, travel time, meals) need the research the
planner had, which a version doesn't keep. They are not run again. The edited version
says so in an `info` issue, and the over-budget check is redone with the new total.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.db import Document
from app.core.errors import AppError
from app.modules.destinations.dataset import Dataset
from app.modules.itinerary.changes import Content
from app.modules.itinerary.schemas import ClockTime, ItineraryVersion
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


ActivityEdit = Annotated[UpdateActivity | RemoveActivity, Field(discriminator="action")]


def not_found_activity() -> AppError:
    return AppError(404, "activity_not_found", "That stop isn't in this plan.")


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def edit_content(
    edit: UpdateActivity | RemoveActivity,
    activity_id: str,
    trip: Document,
    dataset: Dataset | None,
    now: datetime,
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
        before = version.days[d]
        slots = list(before.slots)
        if isinstance(edit, RemoveActivity):
            del slots[i]
        else:
            stop = slots[i]
            changes: Document = {}
            if edit.start is not None:
                changes |= {"start": edit.start, "slot": slot_of(_minutes(edit.start))}
            if edit.note is not None:
                changes["note"] = edit.note.strip() or None
            if edit.pinned is not None:
                changes["pinned"] = edit.pinned
            slots[i] = stop.model_copy(update=changes)
            slots.sort(key=lambda s: _minutes(s.start))  # a day reads in time order
        facts = TripFacts.of(trip)
        days = list(version.days)
        days[d] = relink(before.model_copy(update={"slots": slots}), before, facts.transport)
        edited = version.model_copy(update={"days": days})
        budget = version.budget
        if budget is not None and dataset is not None:
            budget = recost(edited, facts, dataset, now)
        return {
            "days": [day.model_dump(mode="json") for day in days],
            "budget": budget.model_dump(mode="json") if budget is not None else None,
            "issues": _issues(version, budget),
        }

    return content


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
