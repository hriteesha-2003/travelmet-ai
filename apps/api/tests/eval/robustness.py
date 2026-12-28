"""The robustness suite's harness (§19.1, T-401): run an E19–E30 case through the real
planning graph, with a fake model and fake services that fail the way the case says.

Everything a run touches is here, and nothing reaches the network: the places come
through the real Overpass adapter (so E19's cache and E20's failure are the
adapter's own), answered by a mocked endpoint; weather, rates and routing are the
planning fakes, set to fail as their adapters do (tests/unit/planning_fakes.py); the
model is the fake Planner, whose answers a fault edits or replaces.

Curated data is real: each case's destination dataset from data/destinations. The
places are made up, in Overpass's JSON shape, around the dataset's centre; only the
ticketed sights take their OpenStreetMap ids from the dataset's fee list, so the
curated fees apply to them. `run_case` returns the outcome (app/evaluation/outcome.py)
and which faults really happened, so a case can't pass because its fault never fired.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import respx
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import Settings
from app.core.db import Document
from app.evaluation.cases import Case, Curated, Faults, budget_minor
from app.evaluation.outcome import Outcome
from app.integrations.base import Unavailable, make_http_client
from app.integrations.fx import FxRate
from app.integrations.places import OverpassPlaces
from app.llm.base import GenerateOptions, JsonSchema, LlmError, LlmResponse, Message
from app.llm.calls import LlmClient, MemoryCallLog
from app.llm.fake import FakeRequest
from app.modules.destinations.dataset import DATA_DIR, Dataset, load_dataset
from app.planning.checkpointer import state_serializer
from app.planning.deps import Services
from app.planning.graph import GraphWorkflow, build_graph
from app.planning.state import Fix
from app.planning.workflow import JobContext, PlanningFailed, llm_failure_code
from tests.unit.planning_fakes import (
    NOW,
    Answer,
    FakeDatasets,
    FakePlanner,
    FakeRates,
    FakeRouting,
    FakeTrips,
    FakeVersions,
    FakeWeather,
    RecordingProgress,
    all_unavailable,
    trip_doc,
)

URL = "https://overpass.test/api/interpreter"
SETTINGS = Settings(
    app_env="test",
    overpass_url=URL,
    overpass_fallback_urls=[],  # this one server stands for every Overpass server (ADR 0076)
    adapter_backoff_s=0,
    overpass_min_interval_s=0,
    contact_email="ops@travelmet.test",
)
TODAY = NOW.date()
UNKNOWN_ID = "osm:node/999999999"  # in no layout: a place the model made up
JOB_ID = "6b2a6f81c31166ece3d7cf23"


# --- The places: Overpass answers around the destination -----------------------------

SPACING_KM = 1.2  # between neighbouring sights: a 6 × 6 grid spans 6 km
GRID = 6
# Kinds the made-up sights cycle through (app/integrations/places.py's classify), so
# every case's interests have places to match. Every third one is free by OSM's own
# fee=no, so a dear sight has a cheaper one nearby to be swapped for (E27).
SIGHT_TAGS: list[dict[str, str]] = [
    {"amenity": "place_of_worship"},
    {"historic": "monument"},
    {"tourism": "museum", "museum": "history", "fee": "no"},
    {"amenity": "marketplace"},
    {"tourism": "viewpoint"},
    {"historic": "monument", "fee": "no"},
]
FOOD_TAGS: list[dict[str, str]] = [
    {"amenity": "restaurant", "cuisine": "indian"},
    {"amenity": "cafe"},
    {"amenity": "restaurant", "cuisine": "regional"},
]


@dataclass(frozen=True)
class Layout:
    elements: list[dict[str, Any]]
    where: dict[str, tuple[float, float]]  # place id → (lat, lon)
    ticketed: list[str]  # the sights with a curated fee, dearest first

    def answer(self) -> dict[str, Any]:
        return {"version": 0.6, "generator": "Overpass API (test)", "elements": self.elements}


def layout(dataset: Dataset) -> Layout:
    lat0, lon0 = dataset.centre.lat, dataset.centre.lon

    def at(east_km: float, north_km: float) -> tuple[float, float]:
        lat = lat0 + north_km / 111.32
        return round(lat, 6), round(lon0 + east_km / (111.32 * math.cos(math.radians(lat0))), 6)

    half = (GRID - 1) / 2
    cells = sorted(
        ((i - half) * SPACING_KM, (j - half) * SPACING_KM) for i in range(GRID) for j in range(GRID)
    )
    # Farthest from the centre first: the ticketed sights go on the edge, so a plan
    # that keeps to the best-scoring places near the centre needn't pay for them.
    cells.sort(key=lambda c: (-round(math.hypot(*c), 6), c))
    elements: list[dict[str, Any]] = []
    where: dict[str, tuple[float, float]] = {}

    def add(kind: str, number: int, point: tuple[float, float], tags: dict[str, str]) -> str:
        element: dict[str, Any] = {"type": kind, "id": number, "tags": tags}
        if kind == "node":
            element |= {"lat": point[0], "lon": point[1]}
        else:
            element["center"] = {"lat": point[0], "lon": point[1]}
        elements.append(element)
        place_id = f"osm:{kind}/{number}"
        where[place_id] = point
        return place_id

    fees = sorted(dataset.fees, key=lambda f: -max(_typical(v) for v in (f.domestic, f.foreign)))
    ticketed = []
    for fee, cell in zip(fees, cells, strict=False):
        kind, number = fee.osm_ids[0].removeprefix("osm:").split("/")
        tags = {"name": fee.name, "tourism": "museum", "museum": "history"}
        ticketed.append(add(kind, int(number), at(*cell), tags))
    for n, cell in enumerate(cells[len(fees) :]):
        tags = SIGHT_TAGS[n % len(SIGHT_TAGS)]
        add("node", 10_000 + n, at(*cell), {"name": f"Sight {n}", **tags})
    for n in range(30):
        east, north = (n % 5 - 2) * SPACING_KM, (n // 5 - 2.5) * SPACING_KM
        add(
            "node",
            20_000 + n,
            at(east + 0.3, north + 0.3),
            {"name": f"Eatery {n}", **FOOD_TAGS[n % len(FOOD_TAGS)]},
        )
    add("node", 30_000, at(0.2, 0.2), {"name": "Hotel Central", "tourism": "hotel"})
    return Layout(elements, where, ticketed)


def _typical(value: Any) -> Decimal:
    return getattr(value, "typical", Decimal(0))


# --- The model: the fake Planner, and what each fault does to it ----------------------

Edit = Callable[[Answer, dict[str, Any]], Answer]  # (good answer, request JSON) → answer


class FaultyPlanner(FakePlanner):
    """The fake Planner, failing as the case says. `edit` changes its first answer,
    with the request in hand; `always` raises on every call."""

    def __init__(self, *replies: Any, edit: Edit | None = None, always: LlmError | None = None):
        super().__init__(*replies)
        self.edit, self.always, self.edited = edit, always, False

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse:
        if self.always is not None:
            self.requests.append(FakeRequest(list(messages), output_schema, options))
            raise self.always
        if self.edit is not None and not self.requests:
            edit, request = self.edit, json.loads(messages[1].content)
            self.replies.insert(0, lambda answer: edit(answer, request))
            self.edited = True
        return await super().generate_structured(messages, output_schema, options)


def _sights(day: dict[str, Any], request_day: dict[str, Any]) -> list[dict[str, Any]]:
    meals = {m["id"] for m in request_day["meal_candidates"]}
    return [s for s in day["slots"] if s["place_id"] not in meals]


def unknown_id(answer: Answer, _: dict[str, Any]) -> Answer:
    """E26: the first stop is a place nobody offered."""
    answer["days"][0]["slots"][0]["place_id"] = UNKNOWN_ID
    return answer


def over_budget(ticketed: list[str]) -> Edit:
    """E27: the sight slots, in order, take the ticketed sights, dearest first; a later
    slot that already held one of them is dropped, so nothing is planned twice."""

    def edit(answer: Answer, request: dict[str, Any]) -> Answer:
        dear = iter(ticketed)
        for day, asked in zip(answer["days"], request["days"], strict=True):
            sights = _sights(day, asked)
            for stop in sights:
                stop["place_id"] = next(dear, stop["place_id"])
        planned: set[str] = set()
        for day in answer["days"]:
            kept = [s for s in day["slots"] if s["place_id"] not in planned]
            planned |= {s["place_id"] for s in kept}
            day["slots"] = kept
        return answer

    return edit


def zigzag(where: dict[str, tuple[float, float]]) -> Edit:
    """E28: day 1's morning crosses town three times. Of the short sights offered (on
    any day: the model may choose any), the two farthest apart (a, b) and the one
    nearest each (a2, b2), visited a, b, a2, b2. Nearest-neighbour order (a, a2, b,
    b2) crosses once. Lunch and dinner stay."""

    def apart(x: str, y: str) -> float:
        (lat1, lon1), (lat2, lon2) = where[x], where[y]
        return math.hypot(lat1 - lat2, (lon1 - lon2) * math.cos(math.radians(lat1)))

    def edit(answer: Answer, request: dict[str, Any]) -> Answer:
        interests = request["trip"]["interests"]
        short = {
            c["id"]: c for d in request["days"] for c in d["candidates"] if c["visit_min"] <= 45
        }
        a, b = max(((x, y) for x in short for y in short if x < y), key=lambda p: apart(*p))
        rest = [i for i in short if i not in (a, b)]
        a2 = min(rest, key=lambda i: apart(a, i))
        b2 = min((i for i in rest if i != a2), key=lambda i: apart(b, i))
        day, asked = answer["days"][0], request["days"][0]
        meals = [s for s in day["slots"] if s not in _sights(day, asked)]
        stops = zip((a, b, a2, b2), ("09:00", "10:30", "12:00", "13:30"), strict=True)
        day["slots"] = [
            {
                "slot": "morning" if start < "12:00" else "afternoon",
                "place_id": i,
                "start": start,
                "why_tag": next(
                    (t for t in short[i]["interest_tags"] if t in interests), interests[0]
                ),
                "why": "Fits your interests",
            }
            for i, start in stops
        ] + [{**m, "start": "14:45"} if m["slot"] == "afternoon" else m for m in meals]
        for other in answer["days"][1:]:  # nothing twice: the others keep their own sights
            used = {s["place_id"] for s in day["slots"]}
            other["slots"] = [s for s in other["slots"] if s["place_id"] not in used]
        return answer

    return edit


def duplicate_and_no_lunch(answer: Answer, request: dict[str, Any]) -> Answer:
    """E29: day 2's last sight is day 1's first, and day 3 has no lunch."""
    days = answer["days"]
    first = _sights(days[0], request["days"][0])[0]["place_id"]
    _sights(days[1], request["days"][1])[-1]["place_id"] = first
    meals = {m["id"] for m in request["days"][2]["meal_candidates"]}
    days[2]["slots"] = [
        s for s in days[2]["slots"] if not (s["place_id"] in meals and s["slot"] == "afternoon")
    ]
    return answer


def planner_for(faults: Faults, places: Layout) -> FaultyPlanner:
    fault = faults.llm
    if fault == "malformed_once":
        return FaultyPlanner("not json")
    if fault == "always_malformed":
        return FaultyPlanner(*["not json"] * 6)
    if fault == "timeout":
        return FaultyPlanner(always=LlmError("llm_timeout", "no answer in time", "fake"))
    edits: dict[str, Edit] = {
        "unknown_ids": unknown_id,
        "over_budget": over_budget(places.ticketed),
        "zigzag": zigzag(places.where),
        "duplicate_and_no_lunch": duplicate_and_no_lunch,
    }
    return FaultyPlanner(edit=edits[fault] if fault else None)


# --- A run ---------------------------------------------------------------------------


class CountingCache:
    """The places cache, counting what it served."""

    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}
        self.hits = 0

    async def get(self, key: str) -> Any | None:
        found = self.entries.get(key)
        self.hits += found is not None
        return found

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.entries[key] = value


@dataclass
class Run:
    case: Case
    dataset: Dataset
    outcome: Outcome
    fired: list[str]  # the case's faults that really happened, e.g. "places:down"
    budget: tuple[int, str]  # what the trip was given: (minor units, currency)


def dataset_for(case: Case) -> Dataset:
    if not isinstance(case.destination, Curated):
        raise ValueError(f"{case.id}: the robustness suite plans curated destinations only")
    return load_dataset(DATA_DIR / f"{case.destination.slug}.yaml")


def trip_for(case: Case, dataset: Dataset, budget: tuple[int, str]) -> Document:
    start = case.start(TODAY)
    return trip_doc(
        destination={
            "slug": dataset.slug,
            "name": dataset.name,
            "region": None,
            "country": dataset.country,
            "country_code": dataset.country_code,
            "lat": dataset.centre.lat,
            "lon": dataset.centre.lon,
            "osm_id": None,
            "time_zone": {"value": dataset.time_zone},
            "tz": dataset.time_zone,
            "tier": "curated",
        },
        start_date=start.isoformat(),
        end_date=(start + timedelta(days=case.days - 1)).isoformat(),
        days=case.days,
        travellers=case.travellers,
        budget={"amount_minor": budget[0], "currency": budget[1]},
        style=case.style,
        interests=list(case.interests),
        pace=case.pace,
        stay_tier=case.stay_tier,
        transport=case.transport,
        notes=case.notes,
    )


def run_case(case: Case, *, inject: bool = True) -> Run:
    """The case's run; with inject=False, the same trip with nothing going wrong (the
    control, which shows the outcome is the fault's doing)."""
    faults = case.faults if inject else Faults()
    assert faults is not None, f"{case.id} injects no fault"  # the loader checks this too
    return asyncio.run(_run(case, faults))


async def _run(case: Case, faults: Faults) -> Run:
    dataset = dataset_for(case)
    places = layout(dataset)
    rates = FakeRates()
    # The budget is set at the rate the run itself is given, so the level holds for it.
    # With FX down the run gets no rate: the fake's would-be rate sets the amount.
    would_be = await FakeRates().rate(dataset.currency, case.currency or dataset.currency)
    budget = budget_minor(
        case, dataset, rate=would_be.rate if isinstance(would_be, FxRate) else None
    )
    if faults.fx == "down":
        rates = FakeRates(Unavailable("frankfurter", "provider_error", "Frankfurter is down"))
    trip = trip_for(case, dataset, budget)
    start, days = case.start(TODAY), case.days
    weather = FakeWeather(all_unavailable(start, days) if faults.weather == "down" else None)
    routing = FakeRouting(down=faults.routing == "down")
    planner = planner_for(faults, places)
    trips, versions, calls, progress = (
        FakeTrips(trip),
        FakeVersions(),
        MemoryCallLog(),
        RecordingProgress(),
    )
    cache = CountingCache()

    with respx.mock(assert_all_called=False) as overpass:
        route = overpass.post(URL)
        if faults.places == "down_cached":  # an earlier search, while Overpass was up
            route.mock(return_value=httpx.Response(200, json=places.answer()))
            async with make_http_client(SETTINGS) as client:
                warm = OverpassPlaces(client=client, cache=cache, settings=SETTINGS)
                await warm.around(
                    dataset.centre.lat, dataset.centre.lon, radius_m=round(dataset.radius_km * 1000)
                )
            cache.hits = 0
        down = faults.places is not None
        route.mock(
            return_value=httpx.Response(504) if down else httpx.Response(200, json=places.answer())
        )
        calls_before = route.call_count

        async with make_http_client(SETTINGS) as client:
            services = Services(
                trips=trips,
                versions=versions,
                destinations=FakeDatasets([dataset]),
                places=OverpassPlaces(client=client, cache=cache, settings=SETTINGS),
                weather=weather,
                rates=rates,
                routing=routing,
                llm=LlmClient(planner, calls, clock=lambda: NOW),
                clock=lambda: NOW,
                default_radius_m=10_000,
            )
            job = JobContext(
                job_id=JOB_ID,
                user_id=trip["user_id"],
                trip_id=str(trip["_id"]),
                thread_id=f"eval-{case.id}",
                worker_try=1,
                progress=progress,
            )
            saver = InMemorySaver(serde=state_serializer())
            failed = None
            try:
                await GraphWorkflow(services, saver).run(job)
            except PlanningFailed as failure:
                failed = failure.code
            except LlmError as error:
                failed = llm_failure_code(error.code)
        overpass_calls = route.call_count - calls_before

    # A failed run's last checkpoint holds the error, which the production serializer
    # rightly won't load; nothing is read from it.
    states = await _states(saver, job.thread_id) if failed is None else []
    last = states[-1] if states else {}
    candidates = last.get("candidates")
    outcome = Outcome(
        version=versions.only() if versions.docs else None,
        failed=failed,
        fixes=_fixes(states),
        payloads=tuple(planner.payloads()),
        llm_calls=tuple((c.kind, c.outcome) for c in calls.calls),
        researched=frozenset(c.id for c in [*candidates.attractions, *candidates.food])
        if candidates
        else frozenset(),
    )
    evidence = {
        "places:down_cached": cache.hits > 0 and overpass_calls == 0,
        "places:down": overpass_calls > 0 and not cache.entries,
        "routing:down": routing.down and bool(routing.calls or routing.route_calls),
        "weather:down": bool(weather.calls) and weather.result is not None,
        "fx:down": (dataset.currency, case.currency or dataset.currency) in rates.calls
        and isinstance(rates.rate_value, Unavailable),
        "llm:malformed_once": [o for _, o in outcome.llm_calls[:1]] == ["invalid_output"],
        "llm:always_malformed": len(outcome.llm_calls) == 6
        and all(o == "invalid_output" for _, o in outcome.llm_calls),
        "llm:timeout": bool(outcome.llm_calls)
        and all(o == "llm_timeout" for _, o in outcome.llm_calls),
        "llm:unknown_ids": planner.edited and outcome.llm_calls[0][1] == "invalid_output",
        "llm:over_budget": planner.edited,
        "llm:zigzag": planner.edited,
        "llm:duplicate_and_no_lunch": planner.edited,
    }
    fired = [f for f in faults.named() if evidence[f]]
    return Run(case, dataset, outcome, fired, budget)


async def _states(saver: InMemorySaver, thread_id: str) -> list[dict[str, Any]]:
    """The graph's state after each step, oldest first."""
    graph = build_graph().compile(checkpointer=saver)
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    history = [s.values async for s in graph.aget_state_history(config)]
    return list(reversed(history))


def _fixes(states: list[dict[str, Any]]) -> tuple[Fix, ...]:
    """Every validate pass's fixes: each pass stores a new critique."""
    fixes: list[Fix] = []
    previous = None
    for values in states:
        critique = values.get("issues")
        if critique is not None and critique != previous:
            fixes += critique.fixes
            previous = critique
    return tuple(fixes)
