"""Run one quality case (§19.1, T-402): the real planning graph with the configured
model, on recorded API answers (app/evaluation/fixtures.py), in memory.

A run is what a worker does for a generation job, minus the database: the trip is
built from the case, the graph runs to the review step, and the record keeps what
the metrics need (§19.3). Some of that is only in the graph's state: the researched
places, the Planner's first draft before the critic, the day tables. So the run
happens here, in process, not through the API.
"""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, cast

from bson import ObjectId
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.core.db import Document
from app.core.errors import AppError
from app.evaluation.cases import Amount, Case, Curated, budget_minor
from app.evaluation.fixtures import (
    ApiCalls,
    Fixture,
    FixtureMissing,
    RecordedPlaces,
    RecordedRates,
    RecordedRouting,
    RecordedWeather,
)
from app.evaluation.memory import DatasetFiles, MemoryTrips, MemoryVersions
from app.evaluation.outcome import FEASIBILITY, Outcome, check
from app.integrations.base import Unavailable
from app.integrations.fx import FxRate
from app.integrations.places import PlacesResult
from app.integrations.timezones import OfflineTimeZones
from app.llm.base import GenerateOptions, JsonSchema, LlmError, LlmProvider, LlmResponse, Message
from app.llm.calls import LlmClient, MemoryCallLog
from app.modules.destinations.coverage import ensure_can_generate, from_places
from app.modules.destinations.dataset import Dataset
from app.modules.destinations.schemas import SupportedDestination
from app.modules.itinerary.schemas import ItineraryVersion
from app.planning.checkpointer import state_serializer
from app.planning.critic import check as critic_check
from app.planning.deps import Places, Rates, Routing, Services, Similarity, WeatherSource
from app.planning.graph import GraphWorkflow, build_graph
from app.planning.minimum_cost import minimum_cost
from app.planning.nodes.validate import facts_of
from app.planning.state import PlanState
from app.planning.workflow import JobContext, NodeEvent, PlanningFailed, llm_failure_code

EVAL_USER = "6b2a532ef86b6a132e45be01"  # no real user: evaluation runs own nothing
SEED = 42  # §19.4: a fixed seed, where the provider supports one
EXACT_ROUTE_STOPS = 8  # §19.3: shortest ordering computed exactly up to 8 stops


# --- The model, recorded --------------------------------------------------------------


@dataclass
class Exchange:
    payload: dict[str, Any]  # the request's JSON (its user message)
    answer: str | None  # the model's raw text; None when the call failed
    error: str | None = None


class RecordingProvider:
    """The configured model, with the evaluation seed, keeping every exchange."""

    def __init__(self, inner: LlmProvider, seed: int = SEED) -> None:
        self.inner, self.seed = inner, seed
        self.name, self.model = inner.name, inner.model
        self.exchanges: list[Exchange] = []

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse:
        payload = json.loads(messages[1].content)
        options = replace(options or GenerateOptions(), seed=self.seed)
        try:
            response = await self.inner.generate_structured(messages, output_schema, options)
        except LlmError as error:
            self.exchanges.append(Exchange(payload, None, error.code))
            raise
        self.exchanges.append(Exchange(payload, response.content))
        return response


def unknown_ids(exchange: Exchange) -> int | None:
    """Place ids in the answer that its request didn't offer (§19.3 "hallucinated
    IDs"); None when the answer isn't JSON with days of slots."""
    offered = {
        c["id"]
        for d in exchange.payload.get("days", [])
        for c in [*d.get("candidates", []), *d.get("meal_candidates", [])]
    }
    try:
        answer = json.loads(exchange.answer or "")
        ids = [s["place_id"] for d in answer["days"] for s in d["slots"]]
    except (ValueError, KeyError, TypeError):
        return None
    return sum(1 for i in ids if i not in offered)


# --- Progress, timed ------------------------------------------------------------------


@dataclass
class TimedProgress:
    events: list[tuple[str, str, str, float]] = field(default_factory=list)
    clock: Callable[[], float] = time.perf_counter

    async def node(
        self, event: NodeEvent, node: str, message: str, data: dict[str, Any] | None = None
    ) -> None:
        self.events.append((node, event, message, self.clock()))

    def seconds(self) -> dict[str, float]:
        """Time per node, summed over its runs (the planner and validate repeat)."""
        spent: dict[str, float] = {}
        started: dict[str, float] = {}
        for node, event, _, at in self.events:
            if event == "started":
                started[node] = at
            elif event in ("completed", "failed") and node in started:
                spent[node] = round(spent.get(node, 0.0) + at - started.pop(node), 3)
        return spent


# --- A run ----------------------------------------------------------------------------


@dataclass
class Environment:
    """What every run of a session shares: the model, the recordings, the clock."""

    provider: Callable[[], LlmProvider]  # a fresh provider per run
    fixture: Callable[[Case], Fixture]  # the case's destination's recording
    live: LiveAdapters | None  # set when recording: the real services
    live_routes: Routing | None = None  # replay: ask OSRM for a route not recorded
    supported: list[SupportedDestination] = field(default_factory=list)
    default_radius_m: int = 10_000
    api_calls: ApiCalls = field(default_factory=ApiCalls)
    # ADR 0072: places ranked by meaning, as the worker ranks them; None without a model.
    similarity: Similarity | None = None


@dataclass
class LiveAdapters:
    places: Places
    weather: WeatherSource
    rates: Rates
    routing: Routing


def place_of(case: Case, dataset: Dataset | None) -> dict[str, Any]:
    if isinstance(case.destination, Curated):
        assert dataset is not None
        return {
            "slug": dataset.slug,
            "name": dataset.name,
            "region": None,
            "country": dataset.country,
            "country_code": dataset.country_code,
            "lat": dataset.centre.lat,
            "lon": dataset.centre.lon,
            "tz": dataset.time_zone,
            "tier": "curated",
        }
    spec = case.destination.place
    return {
        "slug": None,
        "name": spec.name,
        "region": spec.region,
        "country": spec.country,
        "country_code": spec.country_code,
        "lat": spec.lat,
        "lon": spec.lon,
        "tz": None,  # filled from the offline time zone table
        "tier": case.destination.expected_tier,
    }


def trip_document(
    case: Case, place: dict[str, Any], budget: tuple[int, str], now: datetime
) -> Document:
    """A trip as app/modules/trips/service.py stores it."""
    start = case.start(now.date())
    return {
        "_id": ObjectId(),
        "user_id": EVAL_USER,
        "destination": {
            **place,
            "kind": "city",
            "osm_id": None,
            "time_zone": {"value": place["tz"]},
            "source": {"type": "osm", "name": "OpenStreetMap", "status": "verified"},
        },
        "origin": None,
        "start_date": start.isoformat(),
        "days": case.days,
        "travellers": case.travellers,
        "budget": {"amount_minor": budget[0], "currency": budget[1]},
        "style": case.style,
        "interests": list(case.interests),
        "pace": case.pace,
        "stay_tier": case.stay_tier,
        "transport": case.transport,
        "notes": case.notes,
        "end_date": (start + timedelta(days=case.days - 1)).isoformat(),
        "status": "planning",
        "current_version_id": None,
        "approved_version_id": None,
        "out_of_date": False,
        "created_at": now,
        "updated_at": now,
    }


async def run_quality(case: Case, run: int, env: Environment) -> dict[str, Any]:
    """One run of one quality case, as a JSON-ready record."""
    fixture = env.fixture(case)
    # The recording's time, recording or not: the trip's dates, and so every question
    # asked, are the same in every run of the case.
    now = fixture.recorded_at
    live = env.live
    places = RecordedPlaces(fixture, env.api_calls, live.places if live else None)
    weather = RecordedWeather(fixture, env.api_calls, live.weather if live else None)
    rates = RecordedRates(fixture, env.api_calls, live.rates if live else None)
    routing = RecordedRouting(
        fixture,
        env.api_calls,
        live.routing if live else env.live_routes,
        recording=live is not None,
    )
    record: dict[str, Any] = {"case": case.id, "suite": case.suite, "run": run}
    datasets = DatasetFiles()
    dataset = await datasets.dataset(case.slug) if case.slug else None
    place = place_of(case, dataset)
    try:
        refused = await _audit(case, place, places, env)
    except FixtureMissing as missing:
        return {**record, "passed": False, "error": f"fixture_missing: {missing}"}
    if isinstance(refused, str):
        return {**record, "passed": False, "invalid_case": refused}
    if refused is not None:
        outcome = Outcome(refused=refused)
        return {**record, **_judge(case, outcome, dataset), "refused": refused[0]}

    budget = await _budget(case, dataset, rates)
    trip = trip_document(case, place, budget, now)
    provider = RecordingProvider(env.provider())
    calls, progress, versions = MemoryCallLog(), TimedProgress(), MemoryVersions()
    services = Services(
        trips=MemoryTrips(trip),
        versions=versions,
        destinations=datasets,
        places=places,
        weather=weather,
        rates=rates,
        routing=routing,
        llm=LlmClient(provider, calls, clock=lambda: now),
        clock=lambda: now,
        default_radius_m=env.default_radius_m,
        similarity=env.similarity,
    )
    job = JobContext(
        job_id=str(ObjectId()),
        user_id=EVAL_USER,
        trip_id=str(trip["_id"]),
        thread_id=f"eval-{case.id}-{run}",
        worker_try=1,
        progress=progress,
    )
    saver = InMemorySaver(serde=state_serializer())
    failed, error = None, None
    started = time.perf_counter()
    try:
        await GraphWorkflow(services, saver).run(job)
    except PlanningFailed as failure:
        failed = failure.code
    except LlmError as failure:
        failed = llm_failure_code(failure.code)
    except FixtureMissing as missing:
        error = f"fixture_missing: {missing}"
    total = round(time.perf_counter() - started, 3)
    fixture.save()
    if error:
        return {**record, "passed": False, "error": error}

    states = await _states(saver, job.thread_id) if failed is None else []
    version = versions.last()
    state = states[-1] if states else {}
    outcome = Outcome(
        version=version,
        failed=failed,
        fixes=_fixes(states),
        payloads=tuple(e.payload for e in provider.exchanges),
        llm_calls=tuple((c.kind, c.outcome) for c in calls.calls),
        researched=_researched(state),
    )
    return {
        **record,
        **_judge(case, outcome, dataset),
        "status": version.status if version else None,
        "failed": failed,
        "budget": _budget_record(case, dataset, budget, version),
        "planner_calls": [
            {
                "kind": c.kind,
                "attempt": c.attempt,
                "outcome": c.outcome,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "latency_ms": round(c.latency_ms, 1),
                "unknown_ids": unknown_ids(x),
            }
            for c, x in zip(calls.calls, provider.exchanges, strict=True)
        ],
        "first_draft_critical": _first_draft_critical(states),
        "fixes": sorted({f.check for f in outcome.fixes}),
        "days": _days(version, state) if version else [],
        "relevance": _relevance(version, state, case) if version else None,
        "coverage": _coverage(version, state) if version else None,
        "latency_s": {"total": total, "nodes": progress.seconds()},
        "events": [[n, e, m] for n, e, m, _ in progress.events],
    }


def _judge(case: Case, outcome: Outcome, dataset: Dataset | None) -> dict[str, Any]:
    problems = check(case, outcome, dataset)
    return {"passed": not problems, "problems": problems}


async def _audit(
    case: Case, place: dict[str, Any], places: RecordedPlaces, env: Environment
) -> tuple[str, str] | str | None:
    """For a place with no dataset: its tier, by the coverage audit (§8.7, §19.2).
    Returns a refusal (code, message), a reason the case must be replaced, or None."""
    if isinstance(case.destination, Curated):
        return None
    place["tz"] = await OfflineTimeZones().at(lat=place["lat"], lon=place["lon"])
    found = await places.around(place["lat"], place["lon"])
    tier = from_places(found).tier if isinstance(found, PlacesResult) else "unchecked"
    expected = case.destination.expected_tier
    if tier != expected:
        return f"the coverage audit says {tier}, the case expects {expected}: replace it"
    place["tier"] = tier
    try:
        ensure_can_generate(tier, env.supported)
    except AppError as refusal:
        return refusal.code, refusal.message
    return None


async def _budget(case: Case, dataset: Dataset | None, rates: RecordedRates) -> tuple[int, str]:
    if isinstance(case.budget, Amount) or dataset is None:
        return budget_minor(case, dataset)
    quote = case.currency or dataset.currency
    found = await rates.rate(dataset.currency, quote) if quote != dataset.currency else None
    rate = found.rate if isinstance(found, FxRate) else None
    if quote != dataset.currency and rate is None:
        reason = found.reason if isinstance(found, Unavailable) else "no rate"
        raise FixtureMissing(f"no {dataset.currency}→{quote} rate to set the budget ({reason})")
    return budget_minor(case, dataset, rate=rate)


def _budget_record(
    case: Case, dataset: Dataset | None, budget: tuple[int, str], version: ItineraryVersion | None
) -> dict[str, Any]:
    minimum = (
        minimum_cost(dataset, days=case.days, travellers=case.travellers, tier=case.stay_tier)
        if dataset
        else None
    )
    priced = version.budget if version else None
    return {
        "level": case.budget if isinstance(case.budget, str) else None,
        "amount_minor": budget[0],
        "currency": budget[1],
        "minimum_local_minor": minimum,
        "typical_minor": priced.typical_minor if priced else None,
        "compared": bool(priced and priced.remaining_minor is not None),
        "within": (priced.remaining_minor >= 0)
        if priced and priced.remaining_minor is not None
        else None,
    }


# --- What only the graph's state holds ------------------------------------------------


async def _states(saver: InMemorySaver, thread_id: str) -> list[PlanState]:
    graph = build_graph().compile(checkpointer=saver)
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    history = [cast(PlanState, s.values) async for s in graph.aget_state_history(config)]
    return list(reversed(history))


def _fixes(states: list[PlanState]) -> tuple[Any, ...]:
    fixes: list[Any] = []
    previous = None
    for values in states:
        critique = values.get("issues")
        if critique is not None and critique != previous:
            fixes += critique.fixes
            previous = critique
    return tuple(fixes)


def _researched(state: PlanState) -> frozenset[str]:
    candidates = state.get("candidates")
    if candidates is None:
        return frozenset()
    return frozenset(c.id for c in [*candidates.attractions, *candidates.food])


def _first_draft_critical(states: list[PlanState]) -> bool | None:
    """Whether the Planner's first draft, before any auto-fix, had a critical issue
    (§19.3 "critic revision success" counts those drafts)."""
    first = next((s for s in states if "draft" in s and "issues" not in s), None)
    if first is None:
        return None
    return any(f.severity == "critical" for f in critic_check(first["draft"], facts_of(first)))


def _days(version: ItineraryVersion, state: PlanState) -> list[dict[str, Any]]:
    facts = facts_of(state)
    issues = {(i.day, i.check) for i in version.issues if i.severity != "info"}
    days = []
    for day in version.days:
        route = [a.place.id for a in day.slots]
        travel = facts.travel.minutes(route)
        visit = sum(facts.duration(p) for p in route if facts.is_sight(p))
        days.append(
            {
                "day": day.day,
                "stops": len(route),
                "feasible": not any((day.day, c) in issues for c in FEASIBILITY),
                "travel_share": round(travel / (visit + travel), 4) if visit + travel else None,
                "route_ratio": _route_ratio(route, facts.travel.hop),
            }
        )
    return days


def _route_ratio(route: list[str], hop: Callable[[str, str], Any]) -> float | None:
    """Route length ÷ the shortest ordering of the same stops, any start and end
    (§19.3); exact, so only up to 8 stops."""
    if len(route) < 2 or len(route) > EXACT_ROUTE_STOPS:
        return None  # no route, or too many stops to order exactly
    if len(route) == 2:
        return 1.0  # one leg: either way is the shortest

    def length(order: tuple[str, ...] | list[str]) -> float:
        return sum(hop(a, b).distance_m for a, b in itertools.pairwise(order))

    shortest = min(length(p) for p in itertools.permutations(route))
    return round(length(route) / shortest, 4) if shortest else 1.0


def _relevance(version: ItineraryVersion, state: PlanState, case: Case) -> dict[str, int]:
    """Sights whose "why" tag is a trip interest the place really serves (§19.3)."""
    places = facts_of(state).places
    sights = [
        a for d in version.days for a in d.slots if places[a.place.id].category == "attraction"
    ]
    matched = sum(
        1
        for a in sights
        if a.why.tag in case.interests and a.why.tag in places[a.place.id].interest_tags
    )
    return {"matched": matched, "of": len(sights)}


def _coverage(version: ItineraryVersion, state: PlanState) -> dict[str, list[int]]:
    """[known, shown] per category of displayed field (§19.3 "data-source coverage"):
    budget lines and meal prices (cost), sights' entry fees (fee), each day's weather,
    each leg's distance and time (route). Descriptions (T-207) aren't counted: the run
    plans without Wikipedia, so no stop has one."""
    places = facts_of(state).places
    counts: dict[str, list[int]] = {k: [0, 0] for k in ("cost", "fee", "weather", "route")}

    def add(category: str, known: bool) -> None:
        counts[category][0] += known
        counts[category][1] += 1

    for line in version.budget.lines if version.budget else []:
        add("cost", line.amount.value is not None)
    for day in version.days:
        add("weather", day.weather.value is not None)
        for a in day.slots:
            sight = places[a.place.id].category == "attraction"
            add("fee" if sight else "cost", a.cost.value is not None)
            if a.leg_from_previous is not None:
                add("route", a.leg_from_previous.km.value is not None)
                add("route", a.leg_from_previous.min.value is not None)
    return counts
