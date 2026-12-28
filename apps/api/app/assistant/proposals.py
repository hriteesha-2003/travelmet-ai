"""Changes the assistant proposes (ASST-04, §10.9, T-304).

The model may only ask for edits the traveller could make by hand: remove a stop,
move it to another day or place in a day, start it at another time, pin or unpin it.
Never text: a note in the plan stays the traveller's own words, and the model can't
add a place (replacing one is the plan's own Replace, with its candidates).

A proposal is checked by running the same edit functions the plan's edit endpoint
runs (app/modules/itinerary/edits.py), on a copy: a change that would fail there
isn't proposed. Its summary and the budget's total before and after are worked out
in code from the plan, never written by the model. Apply runs them again on the
version as stored, through `apply_change("assistant")`: the same validation, and a
new version (§11.3). A proposal made on another revision of the plan is stale.
"""

from datetime import datetime
from typing import Self

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from app.assistant.context import AssistantContext
from app.assistant.tools import Offered
from app.core.db import Document
from app.llm.base import JsonSchema
from app.modules.assistant.schemas import ChangeAction, Proposal, ProposedEdit
from app.modules.destinations.dataset import Dataset
from app.modules.itinerary.changes import Content
from app.modules.itinerary.edits import (
    Edit,
    MoveActivity,
    RemoveActivity,
    UpdateActivity,
    edit_content,
)
from app.modules.itinerary.schemas import Activity, ClockTime, ItineraryVersion
from app.modules.trips.options import MAX_DAYS
from app.planning.budget import format_money
from app.planning.rules import MAX_PLACE_NAME

MAX_CHANGES = 5
MAX_POSITION = 20


class ProposedChange(BaseModel):
    """One change as the model asks for it: flat, and checked against this plan."""

    model_config = ConfigDict(extra="forbid")

    action: ChangeAction
    stop: str = Field(min_length=1, max_length=40)  # an activity id of the plan
    day: int | None = Field(default=None, ge=1, le=MAX_DAYS)  # move
    position: int | None = Field(default=None, ge=1, le=MAX_POSITION)  # move
    start: ClockTime | None = None  # retime

    @model_validator(mode="after")
    def _fits(self, info: ValidationInfo) -> Self:
        if self.action == "move" and self.day is None:
            raise ValueError("a move names the day to move to")
        if self.action == "retime" and self.start is None:
            raise ValueError("a retime names the new start time")
        offered = info.context if isinstance(info.context, Offered) else None
        if offered is not None:
            if self.stop not in offered.stops:
                raise ValueError(f"{self.stop!r} is not a stop in this plan")
            if self.day is not None and self.day > offered.days:
                raise ValueError(f"the trip has {offered.days} days")
        return self


class ChangeList(BaseModel):
    """The draft. Nothing beside the changes, so an injected `"apply": true` or a link
    fails the draft as an unknown field would (T-310)."""

    model_config = ConfigDict(extra="forbid")

    changes: list[ProposedChange] = Field(default_factory=list, max_length=MAX_CHANGES)


def change_schema(offered: Offered) -> JsonSchema:
    """`ChangeList`'s schema, with `stop` and `day` narrowed to this plan."""
    schema = ChangeList.model_json_schema()
    item = schema["$defs"]["ProposedChange"]["properties"]
    item["stop"] = {"type": "string", "enum": sorted(offered.stops)}
    item["day"] = {"anyOf": [{"type": "integer", "minimum": 1, "maximum": offered.days},
                             {"type": "null"}], "default": None}  # fmt: skip
    return schema


def edit_of(change: ProposedEdit, revision: int) -> Edit:
    """The plan's own edit for one change."""
    if change.action == "remove":
        return RemoveActivity(action="remove", revision=revision)
    if change.action == "move":
        index = (change.position - 1) if change.position else MAX_POSITION  # clamped: the end
        return MoveActivity(action="move", day=change.day or 1, index=index, revision=revision)
    if change.action == "retime":
        return UpdateActivity(action="update", start=change.start, revision=revision)
    return UpdateActivity(action="update", pinned=change.action == "pin", revision=revision)


def chained(
    changes: list[ProposedEdit], revision: int, trip: Document, dataset: Dataset | None,
    now: datetime,
) -> Content:  # fmt: skip
    """One content function for every change, in order, each on the plan as the ones
    before it left it: the same functions the plan's edit endpoint runs."""

    def content(source: Document) -> Document:
        doc = dict(source)
        fields: Document = {}
        for change in changes:
            edit = edit_of(change, revision)
            fields = edit_content(edit, change.activity_id, trip, dataset, now)(doc)
            doc = {**doc, **fields}
        return fields

    return content


def draft(
    context: AssistantContext,
    asked: list[ProposedChange],
    dataset: Dataset | None,
    now: datetime,
) -> Proposal:
    """The proposal for these changes, tried on a copy of the plan first. Raises the
    edit's own `AppError` when one can't be made."""
    version = context.version
    if version is None:
        raise ValueError("no plan to change")
    changes = [_described(version, c) for c in asked]
    trip = context.trip.model_dump(mode="json")
    source = version.model_dump(mode="json")
    after = chained(changes, version.revision, trip, dataset, now)(source)
    budget_after = after.get("budget")
    before = version.budget
    return Proposal(
        id=str(ObjectId()),
        version_id=context.version_id or "",
        revision=version.revision,
        changes=changes,
        typical_before=format_money(before.typical_minor, before.currency) if before else None,
        typical_after=(
            format_money(budget_after["typical_minor"], budget_after["currency"])
            if budget_after
            else None
        ),
    )


def _described(version: ItineraryVersion, change: ProposedChange) -> ProposedEdit:
    found = _find(version, change.stop)
    day, stop = found if found else (0, None)
    name = (stop.place.name.value or "this stop")[:MAX_PLACE_NAME] if stop else "this stop"
    if change.action == "remove":
        summary = f"Remove {name} from day {day}"
    elif change.action == "move":
        where = f"as stop {change.position} " if change.position else ""
        summary = (
            f"Move {name} {where}on day {day}"
            if change.day == day
            else f"Move {name} from day {day} to day {change.day}"
            + (f", as stop {change.position}" if change.position else "")
        )
    elif change.action == "retime":
        was = f" (now {stop.start})" if stop else ""
        summary = f"Start {name} at {change.start}{was}"
    elif change.action == "pin":
        summary = f"Pin {name}, so planning again keeps it"
    else:
        summary = f"Unpin {name}"
    return ProposedEdit(
        activity_id=change.stop,
        action=change.action,
        day=change.day if change.action == "move" else None,
        position=change.position if change.action == "move" else None,
        start=change.start if change.action == "retime" else None,
        summary=summary,
    )


def _find(version: ItineraryVersion, activity_id: str) -> tuple[int, Activity] | None:
    for day in version.days:
        for stop in day.slots:
            if stop.id == activity_id:
                return day.day, stop
    return None
