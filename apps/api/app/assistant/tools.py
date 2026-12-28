"""The assistant's read-only lookups (ASST-03, §10.9, T-302).

- `itinerary` (optional `day`): the current version's stops, times and costs.
- `budget`: the version's estimate, line by line, against the trip's budget.
- `weather` (optional `day`): the forecast, or the usual weather for those dates.
- `nearby_places` (optional `near`, a stop's id; optional `kind`): places from
  OpenStreetMap close to that stop, or to the destination, that aren't in the plan.

None of them writes anything. Each returns `ok` with data, or `unavailable` with a
reason and a sentence for the traveller (§14 honest data): a lookup that fails,
crashes or has nothing to look at says so, and the answer carries that sentence
whatever the model writes. Text from OpenStreetMap and the plan is cut to fixed
lengths (§16.4); the traveller's own notes are scrubbed (app/planning/privacy.py).
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from app.assistant.context import AssistantContext
from app.core.clock import Clock
from app.core.provenance import Fact, SourceRef
from app.integrations.base import Unavailable
from app.integrations.places import PlacesResult
from app.integrations.weather import WeatherResult
from app.llm.base import JsonSchema
from app.modules.destinations.dataset import Dataset
from app.modules.destinations.service import distance_km
from app.modules.itinerary.schemas import Activity, Money
from app.modules.trips.options import MAX_DAYS
from app.planning.budget import format_money
from app.planning.privacy import scrub_notes
from app.planning.rules import MAX_PLACE_NAME, MAX_TAG_TEXT

logger = logging.getLogger(__name__)

# `propose_change` isn't a lookup: it asks the assistant to draft a change (T-304).
ToolName = Literal["itinerary", "budget", "weather", "nearby_places", "propose_change"]
Status = Literal["ok", "unavailable"]
TOOL_NAMES: tuple[ToolName, ...] = get_args(ToolName)
Kind = Literal["food", "attraction"]
MAX_CALLS = 3  # lookups per question
NEARBY_LIMIT = 5  # places per nearby_places lookup
MAX_NOTE = 200  # a stop's note, as the model sees it

LABEL: dict[ToolName, str] = {
    "itinerary": "The plan",
    "budget": "The budget",
    "weather": "The weather",
    "nearby_places": "Nearby places",
    "propose_change": "The change",
}


# --- What the model may ask for --------------------------------------------------------


@dataclass(frozen=True)
class Offered:
    """What a lookup may name: the trip's days and the current version's stops."""

    days: int
    stops: frozenset[str] = frozenset()


class ToolCall(BaseModel):
    """One lookup. Flat, with every argument optional, so a small model can fill it;
    arguments a tool doesn't take are ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: ToolName
    day: int | None = Field(default=None, ge=1, le=MAX_DAYS)
    near: str | None = Field(default=None, max_length=40)
    kind: Kind | None = None

    @model_validator(mode="after")
    def _offered(self, info: ValidationInfo) -> Self:
        offered = info.context if isinstance(info.context, Offered) else None
        if offered is not None:
            if self.day is not None and self.day > offered.days:
                raise ValueError(f"day: the trip has {offered.days} days")
            if self.near is not None and self.near not in offered.stops:
                raise ValueError("near: not one of the plan's stop ids")
        return self

    def args(self) -> dict[str, int | str]:
        given = {"day": self.day, "near": self.near, "kind": self.kind}
        return {k: v for k, v in given.items() if v is not None}


class ToolChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tools: list[ToolCall] = Field(default_factory=list, max_length=MAX_CALLS)


def choice_schema(offered: Offered) -> JsonSchema:
    """`ToolChoice`'s schema with `day` and `near` narrowed to this trip, so a provider
    that enforces schemas (Ollama does) can't name a day or a stop that isn't there."""
    stop: JsonSchema = (
        {"type": "string", "enum": sorted(offered.stops)} if offered.stops else {"type": "null"}
    )
    call: JsonSchema = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "enum": list(TOOL_NAMES)},
            "day": {
                "anyOf": [
                    {"type": "integer", "minimum": 1, "maximum": offered.days},
                    {"type": "null"},
                ]
            },
            "near": {"anyOf": [stop, {"type": "null"}]},
            "kind": {"anyOf": [{"type": "string", "enum": list(get_args(Kind))}, {"type": "null"}]},
        },
        "required": ["name"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"tools": {"type": "array", "items": call, "maxItems": MAX_CALLS}},
        "required": ["tools"],
        "additionalProperties": False,
    }


def offered_by(context: AssistantContext) -> Offered:
    stops = (
        frozenset(s.id for d in context.version.days for s in d.slots)
        if context.version is not None
        else frozenset()
    )
    return Offered(days=context.trip.days, stops=stops)


# --- What a lookup found ---------------------------------------------------------------


@dataclass(frozen=True)
class ToolResult:
    call: ToolCall
    status: Status
    data: dict[str, Any]  # what the model is shown
    reason: str | None = None  # a stable code, when unavailable
    notice: str | None = None  # the sentence the traveller sees, when unavailable
    sources: tuple[SourceRef, ...] = field(default=())

    def lookup(self) -> dict[str, Any]:
        """The result as the answer request carries it."""
        return {
            "tool": self.call.name,
            "args": self.call.args(),
            "status": self.status,
            "result": self.data,
        }


def unavailable(call: ToolCall, reason: str, notice: str) -> ToolResult:
    return ToolResult(
        call=call,
        status="unavailable",
        data={"unavailable": notice},
        reason=reason,
        notice=notice,
    )


# --- The lookups -------------------------------------------------------------------------


class Places(Protocol):
    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable: ...


class Weather(Protocol):
    async def for_dates(
        self, lat: float, lon: float, *, tz: str | None, start: Any, end: Any, now: Any = None
    ) -> WeatherResult: ...


class Datasets(Protocol):
    async def dataset(self, slug: str) -> Dataset | None: ...


NO_PLAN = "There's no plan for this trip yet, so {what} is unavailable."


@dataclass(frozen=True)
class Tools:
    """The lookups, with the services they read. Built once per worker."""

    places: Places
    weather: Weather
    datasets: Datasets
    default_radius_m: int
    clock: Clock

    async def run_all(self, calls: list[ToolCall], context: AssistantContext) -> list[ToolResult]:
        """Every lookup, at the same time; results in the order asked."""
        return list(await asyncio.gather(*(self.run(c, context) for c in calls)))

    async def run(self, call: ToolCall, context: AssistantContext) -> ToolResult:
        """One lookup. A crash is logged and becomes `unavailable`, never an answer
        made up around it."""
        try:
            if call.name == "itinerary":
                return itinerary(call, context)
            if call.name == "budget":
                return budget(call, context)
            if call.name == "weather":
                return await self._weather(call, context)
            if call.name == "nearby_places":
                return await self._nearby(call, context)
            raise ValueError(f"{call.name} is not a lookup")  # propose_change: the graph's
        except Exception:
            logger.exception("assistant_tool_failed", extra={"tool": call.name})
            return unavailable(call, "tool_error", f"{LABEL[call.name]} is unavailable right now.")

    async def _weather(self, call: ToolCall, context: AssistantContext) -> ToolResult:
        trip = context.trip
        place = trip.destination
        result = await self.weather.for_dates(
            place.lat, place.lon, tz=place.tz, start=trip.start_date, end=trip.end_date,
            now=self.clock(),
        )  # fmt: skip
        days = [(n, d) for n, d in enumerate(result.days, start=1) if call.day in (None, n)]
        known = [d for _, d in days if d.value is not None]
        if not known:
            reason = next((d.source.reason for _, d in days if d.source.reason), None)
            return unavailable(
                call,
                reason or "provider_error",
                "The weather is unavailable right now: the weather service didn't answer.",
            )
        rows: list[dict[str, Any]] = []
        for n, d in days:
            if d.value is None:
                rows.append({"day": n, "date": d.date.isoformat(), "weather": "unavailable"})
                continue
            rows.append(
                {
                    "day": n,
                    "date": d.date.isoformat(),
                    "kind": "forecast" if d.source.status == "forecast" else "usual for the date",
                    "summary": d.value.summary,
                    "high_c": d.value.t_max_c,
                    "low_c": d.value.t_min_c,
                    "rain_chance_percent": d.value.rain_prob,
                }
            )
        sources = tuple({d.source.name: d.source for _, d in days}.values())
        return ToolResult(call=call, status="ok", data={"days": rows}, sources=sources)

    async def _nearby(self, call: ToolCall, context: AssistantContext) -> ToolResult:
        trip, version = context.trip, context.version
        place = trip.destination
        stop = _stop(context, call.near) if call.near else None
        lat, lon = (stop.place.lat, stop.place.lon) if stop else (place.lat, place.lon)
        area = await self._area(context)
        result = await self.places.around(area[0], area[1], radius_m=area[2])
        if isinstance(result, Unavailable):
            return unavailable(
                call,
                result.reason,
                "Nearby places are unavailable right now: OpenStreetMap didn't answer.",
            )
        in_plan = (
            {s.place.id for d in version.days for s in d.slots} if version is not None else set()
        )
        kinds: set[str] = {call.kind} if call.kind else {"food", "attraction"}
        found = [p for p in result.places if p.category in kinds and p.id not in in_plan]
        found.sort(key=lambda p: distance_km(lat, lon, p.lat, p.lon))
        rows = [
            {
                "id": p.id,
                "name": p.name[:MAX_PLACE_NAME],
                "category": p.category,
                "kind": p.kind,
                "metres_away": round(distance_km(lat, lon, p.lat, p.lon) * 1000),
                "opening_hours": (p.tags.get("opening_hours") or "")[:MAX_TAG_TEXT] or None,
            }
            for p in found[:NEARBY_LIMIT]
        ]
        near = stop.place.name.value if stop else place.name
        data = {"near": (near or place.name)[:MAX_PLACE_NAME], "places": rows}
        sources = (result.places[0].source,) if result.places else ()
        return ToolResult(call=call, status="ok", data=data, sources=sources)

    async def dataset_for(self, context: AssistantContext) -> Dataset | None:
        """The trip's curated dataset, for working out a change's budget (T-304)."""
        slug = context.trip.destination.slug
        return await self.datasets.dataset(slug) if slug else None

    async def _area(self, context: AssistantContext) -> tuple[float, float, int]:
        """Where planning searched (app/planning/nodes/context.py), so the answer comes
        from the same cached search: a curated dataset's area, else around the place."""
        place = context.trip.destination
        if place.tier == "curated" and place.slug:
            dataset = await self.datasets.dataset(place.slug)
            if dataset is not None and dataset.tier == "curated":
                return dataset.centre.lat, dataset.centre.lon, round(dataset.radius_km * 1000)
        return place.lat, place.lon, self.default_radius_m


def itinerary(call: ToolCall, context: AssistantContext) -> ToolResult:
    version = context.version
    if version is None:
        return unavailable(call, "no_plan_yet", NO_PLAN.format(what="the itinerary"))
    days = [d for d in version.days if call.day in (None, d.day)]
    data = {
        "days": [
            {
                "day": d.day,
                "date": d.date.isoformat(),
                "title": d.title.value,
                "stops": [_stop_row(s) for s in d.slots],
            }
            for d in days
        ]
    }
    source = SourceRef(type="derived", name="The trip's current plan", status="estimated")
    return ToolResult(call=call, status="ok", data=data, sources=(source,))


def budget(call: ToolCall, context: AssistantContext) -> ToolResult:
    version, trip = context.version, context.trip
    if version is None:
        return unavailable(call, "no_plan_yet", NO_PLAN.format(what="the budget"))
    found = version.budget
    if found is None:
        return unavailable(
            call,
            "no_cost_data",
            "The budget is unavailable: there are no prices for this destination.",
        )
    currency = found.currency
    data: dict[str, Any] = {
        "typical_total": format_money(found.typical_minor, currency),
        "range": f"{format_money(found.low_minor, currency)} to "
        f"{format_money(found.high_minor, currency)}",
        "per_person": format_money(found.per_person_minor, currency),
        "trip_budget": format_money(trip.budget.amount_minor, trip.budget.currency),
        "left_over": (
            format_money(found.remaining_minor, currency)
            if found.remaining_minor is not None
            else "unavailable: no exchange rate to compare with the trip's budget"
        ),
        "share_of_budget_used": (
            f"{round(found.utilisation * 100)}%" if found.utilisation is not None else None
        ),
        "items_with_unknown_cost": found.unknown_items,
        "lines": [
            {
                "category": line.category,
                "amount": _money(line.amount),
                "from": "the traveller's own estimate"
                if line.amount.source.type == "user_input"
                else "calculated",
                "items_with_unknown_cost": line.unknown_items,
            }
            for line in found.lines
        ],
    }
    return ToolResult(
        call=call, status="ok", data=data, sources=(found.source,) if found.source else ()
    )


def _stop(context: AssistantContext, activity_id: str) -> Activity | None:
    if context.version is None:
        return None
    return next((s for d in context.version.days for s in d.slots if s.id == activity_id), None)


def _stop_row(stop: Activity) -> dict[str, Any]:
    return {
        "id": stop.id,
        "slot": stop.slot,
        "start": stop.start,
        "place": (stop.place.name.value or "unknown")[:MAX_PLACE_NAME],
        "minutes": stop.duration_min.value,
        "cost_per_person": _money(stop.cost),
        "pinned": stop.pinned,
        "note": scrub_notes(stop.note, MAX_NOTE),
    }


def _money(fact: Fact[Money]) -> str:
    money = fact.value
    if money is None:
        return "unavailable"
    if money.low_minor == money.high_minor:
        return format_money(money.typical_minor, money.currency)
    low, high = (
        format_money(money.low_minor, money.currency),
        format_money(money.high_minor, money.currency),
    )
    return f"{low} to {high}"
