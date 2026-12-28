"""Fakes for the planning graph's services (app/planning/deps.py), and builders for
the data they return.

Curated data is the real Jaipur dataset and shared defaults from data/destinations,
so the cost and duration tests check the values a user would see. Places are
made up here, shaped like the Overpass adapter's output.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from bson import ObjectId
from langgraph.runtime import Runtime

from app.core.db import Document
from app.core.provenance import SourceRef
from app.integrations.base import Unavailable
from app.integrations.fx import FxRate, same_currency
from app.integrations.places import Place, PlacesResult, osm_url
from app.integrations.routing import (
    Matrix,
    Point,
    Route,
    RouteLeg,
    fallback_matrix,
    fallback_route,
    straight_line_m,
)
from app.integrations.weather import DayWeather, Weather, WeatherResult, forecast_source
from app.integrations.weather import unavailable as no_weather
from app.llm.base import GenerateOptions, JsonSchema, LlmError, LlmResponse, Message, Usage
from app.llm.calls import LlmClient, MemoryCallLog
from app.llm.fake import FakeRequest
from app.modules.destinations.dataset import (
    DATA_DIR,
    Dataset,
    Defaults,
    load_dataset,
    load_defaults,
)
from app.modules.itinerary.repository import REVIEWABLE, SavedVersion
from app.modules.itinerary.schemas import ItineraryVersion
from app.planning.deps import PlanDeps, Services
from app.planning.workflow import JobContext, NodeEvent, Regenerate

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
ROUTE_SOURCE = SourceRef(
    type="api_live",
    name="OSRM",
    url="https://router.project-osrm.org/route/v1/driving/",
    retrieved_at=NOW,
    status="verified",
    confidence="high",
)
USER = "6b2a532ef86b6a132e45bded"
JAIPUR = load_dataset(DATA_DIR / "jaipur.yaml")
DEFAULTS = load_defaults()
CENTRE = (JAIPUR.centre.lat, JAIPUR.centre.lon)


def trip_doc(**over: Any) -> Document:
    """A trip as app/modules/trips/service.py stores it: a curated Jaipur trip."""
    doc: Document = {
        "_id": ObjectId(),
        "user_id": USER,
        "destination": {
            "slug": "jaipur",
            "name": "Jaipur",
            "region": "Rajasthan",
            "country": "India",
            "country_code": "IN",
            "lat": 26.9167,
            "lon": 75.8167,
            "kind": "city",
            "osm_id": "R1950063",
            "time_zone": {"value": "Asia/Kolkata"},
            "tz": "Asia/Kolkata",
            "tier": "curated",
            "source": {"type": "osm", "name": "OpenStreetMap", "status": "verified"},
        },
        "origin": None,
        "start_date": "2027-01-14",
        "days": 3,
        "travellers": 2,
        "budget": {"amount_minor": 4_000_000, "currency": "INR"},
        "style": "cultural",
        "interests": ["history", "food"],
        "pace": "balanced",
        "stay_tier": "mid_range",
        "transport": "mixed",
        "notes": None,
        "end_date": "2027-01-16",
        "status": "planning",
        "current_version_id": None,
        "approved_version_id": None,
        "out_of_date": False,
        "created_at": NOW,
        "updated_at": NOW,
    }
    destination = over.pop("destination", None)
    if destination:
        doc["destination"] = {**doc["destination"], **destination}
    doc.update(over)
    return doc


def place(
    osm_id: str,
    name: str,
    kind: str,
    *,
    category: str = "attraction",
    lat: float = CENTRE[0],
    lon: float = CENTRE[1],
    tags: dict[str, str] | None = None,
    also_ids: list[str] | None = None,
) -> Place:
    return Place(
        id=osm_id,
        name=name,
        category=category,  # type: ignore[arg-type]  # Place's Literal; tests pass valid ones
        kind=kind,
        lat=lat,
        lon=lon,
        tags={"name": name, **(tags or {})},
        also_ids=also_ids or [],
        source=SourceRef(
            type="osm",
            name="OpenStreetMap",
            url=osm_url(osm_id),
            retrieved_at=NOW,
            status="verified",
            confidence="high",
            licence="ODbL-1.0",
            attribution="© OpenStreetMap contributors",
        ),
    )


def filler(category: str, n: int, *, start: int = 1000, kind: str | None = None) -> list[Place]:
    """`n` plain places north of the centre, each 100 m further out."""
    kind = kind or ("attraction" if category == "attraction" else "restaurant")
    return [
        place(
            f"osm:node/{start + i}",
            f"{category.title()} {i}",
            kind,
            category=category,
            lat=CENTRE[0] + 0.0009 * (i + 1),
        )
        for i in range(n)
    ]


def places_result(places: list[Place], *, radius_m: int = 10_000) -> PlacesResult:
    counts = {"attraction": 0, "food": 0, "stay": 0}
    for p in places:
        counts[p.category] += 1
    return PlacesResult(
        lat=CENTRE[0],
        lon=CENTRE[1],
        radius_m=radius_m,
        places=places,
        counts=counts,  # type: ignore[arg-type]
        retrieved_at=NOW,
    )


def enough_places() -> list[Place]:
    """Comfortably above the Map-only minimums, with a few known Jaipur sights."""
    return [
        place("osm:relation/2591473", "Amber Fort", "fort", tags={"opening_hours": "08:00-17:30"}),
        place("osm:node/542886858", "Hawa Mahal", "palace"),
        place(
            "osm:node/1496872519",
            "Albert Hall Museum",
            "museum",
            also_ids=["osm:node/9"],
            tags={"museum": "art"},
        ),
        place("osm:way/1", "Central Park", "park", tags={"fee": "no"}),
        place("osm:node/2", "Hotel Pearl", "hotel", category="stay"),
        *filler("attraction", 30),
        *filler("food", 30, start=5000),
    ]


class FakeTrips:
    def __init__(self, *docs: Document) -> None:
        self.docs = {str(d["_id"]): d for d in docs}

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        doc = self.docs.get(trip_id)
        return dict(doc) if doc and doc["user_id"] == user_id else None

    async def set_current_version(
        self, *, user_id: str, trip_id: str, version_id: str, now: datetime, fresh: bool = False
    ) -> bool:
        doc = self.docs.get(trip_id)
        if doc is None or doc["user_id"] != user_id:
            return False
        doc["current_version_id"] = version_id
        if fresh:
            doc["out_of_date"] = False
        return True

    async def set_review_outcome(
        self,
        *,
        user_id: str,
        trip_id: str,
        status: str,
        approved_version_id: str | None,
        now: datetime,
    ) -> bool:
        doc = self.docs.get(trip_id)
        if doc is None or doc["user_id"] != user_id:
            return False
        doc.update(status=status, approved_version_id=approved_version_id)
        return True


class FakeVersions:
    """The versions collection, with the repository's rule: one version per job. Set
    `hold` to make a save wait after storing its version, until it is set (a worker
    that dies before the save step's checkpoint is written); `inserted` is set then."""

    def __init__(self) -> None:
        self.docs: list[Document] = []
        self.pools: dict[str, Document] = {}
        self.calls = 0
        self.hold: asyncio.Event | None = None
        self.inserted = asyncio.Event()
        self.fail_decide = False  # the next decide raises, as when MongoDB is down

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        return next(
            (d for d in self.docs if str(d["_id"]) == version_id and d["user_id"] == user_id),
            None,
        )

    async def save_candidates(self, *, user_id: str, trip_id: str, pool: Document) -> None:
        self.pools[trip_id] = pool

    async def save_generated(
        self, *, user_id: str, trip_id: str, job_id: str, build: Callable[[int], Document]
    ) -> SavedVersion:
        self.calls += 1
        mine = [d for d in self.docs if (d["user_id"], d["trip_id"]) == (user_id, trip_id)]
        existing = next((d for d in mine if d["generation"]["job_id"] == job_id), None)
        if existing is not None:
            return SavedVersion(existing["_id"], existing["version"], existing["status"], False)
        doc = {**build(len(mine) + 1), "_id": str(ObjectId())}
        self.docs.append(doc)
        self.inserted.set()
        if self.hold is not None:
            await self.hold.wait()
        return SavedVersion(doc["_id"], doc["version"], doc["status"], True)

    async def decide(
        self, *, user_id: str, version_id: str, review: Document, now: datetime
    ) -> Document | None:
        """The repository's rule: only a version under review, and approving
        needs_review only with the acknowledgement; the same job again is a no-op."""
        if self.fail_decide:
            self.fail_decide = False
            raise RuntimeError("database unavailable")
        doc = next((d for d in self.docs if d["_id"] == version_id), None)
        if doc is None or doc["user_id"] != user_id:
            return None
        approve = review["decision"] == "approve"
        allowed = ("proposed",) if approve and not review["acknowledged_issues"] else REVIEWABLE
        again = (doc.get("review") or {}).get("job_id") == review["job_id"]
        if doc["status"] not in allowed and not again:
            return None
        status = {"approve": "approved", "reject": "rejected"}.get(review["decision"], "superseded")
        doc.update(status=status, review=review, updated_at=now)
        return dict(doc)

    async def supersede_approved(
        self, *, user_id: str, trip_id: str, keep: str, now: datetime
    ) -> int:
        older = [
            d
            for d in self.docs
            if (d["user_id"], d["trip_id"], d["status"]) == (user_id, trip_id, "approved")
            and d["_id"] != keep
        ]
        for doc in older:
            doc.update(status="superseded", updated_at=now)
        return len(older)

    def by_id(self, version_id: str) -> ItineraryVersion:
        doc = next(d for d in self.docs if d["_id"] == version_id)
        return ItineraryVersion.model_validate({k: v for k, v in doc.items() if k != "_id"})

    def only_id(self) -> str:
        (doc,) = self.docs
        return str(doc["_id"])

    def only(self) -> ItineraryVersion:
        (doc,) = self.docs
        return ItineraryVersion.model_validate({k: v for k, v in doc.items() if k != "_id"})


class FakeDatasets:
    def __init__(
        self, datasets: list[Dataset] | None = None, defaults: Defaults | None = DEFAULTS
    ) -> None:
        self.datasets = {d.slug: d for d in (datasets if datasets is not None else [JAIPUR])}
        self.defaults_doc = defaults

    async def dataset(self, slug: str) -> Dataset | None:
        return self.datasets.get(slug)

    async def defaults(self) -> Defaults | None:
        return self.defaults_doc


class FakePlaces:
    def __init__(self, result: PlacesResult | Unavailable | None = None) -> None:
        self.result = result if result is not None else places_result(enough_places())
        self.calls: list[tuple[float, float, int | None]] = []

    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable:
        self.calls.append((lat, lon, radius_m))
        return self.result


def forecast(start: date, days: int) -> WeatherResult:
    source = forecast_source("https://api.open-meteo.com/v1/forecast", NOW)
    return WeatherResult(
        days=[
            DayWeather(
                date=start + timedelta(days=i),
                value=Weather(
                    t_max_c=24.0,
                    t_min_c=9.0,
                    rain_prob=10,
                    precipitation_mm=0.0,
                    code=0,
                    summary="Clear sky",
                ),
                source=source,
            )
            for i in range(days)
        ]
    )


class FakeWeather:
    """Returns `result`, or a forecast for the asked dates. Set `hold` to make calls
    wait until it is set (a worker that stops part-way)."""

    def __init__(self, result: WeatherResult | None = None) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []
        self.hold: asyncio.Event | None = None
        self.called = asyncio.Event()

    async def for_dates(
        self,
        lat: float,
        lon: float,
        *,
        tz: str | None,
        start: date,
        end: date,
        now: datetime | None = None,
    ) -> WeatherResult:
        self.calls.append({"lat": lat, "lon": lon, "tz": tz, "start": start, "end": end})
        self.called.set()
        if self.hold is not None:
            await self.hold.wait()
        return self.result or forecast(start, (end - start).days + 1)


def all_unavailable(start: date, days: int) -> WeatherResult:
    return WeatherResult(
        days=[no_weather(start + timedelta(days=i), "weather_unavailable") for i in range(days)]
    )


class FakeRates:
    def __init__(self, rate: FxRate | Unavailable | None = None) -> None:
        self.rate_value = rate
        self.calls: list[tuple[str, str]] = []

    async def rate(self, base: str, quote: str) -> FxRate | Unavailable:
        self.calls.append((base, quote))
        if self.rate_value is not None:
            return self.rate_value
        if base == quote:
            return same_currency(base)
        return FxRate(
            base=base,
            quote=quote,
            rate=Decimal("0.01198"),
            rate_date=date(2026, 12, 21),
            source=SourceRef(
                type="api_live",
                name="Frankfurter",
                url=f"https://api.frankfurter.dev/v1/latest?base={base}&symbols={quote}",
                retrieved_at=NOW,
                status="verified",
                confidence="high",
            ),
        )


class FakeRouting:
    """A road matrix shaped like OSRM's: road distance = straight line × 1.25, driven at
    25 km/h. `down=True` returns the adapter's labelled straight-line estimate instead,
    as the real adapter does when OSRM fails."""

    def __init__(self, *, down: bool = False) -> None:
        self.down = down
        self.calls: list[list[Point]] = []  # matrices
        self.route_calls: list[list[Point]] = []

    async def route(self, points: list[Point]) -> Route:
        self.route_calls.append(points)
        if self.down:
            return fallback_route(points, "routing_unavailable")
        legs = [
            RouteLeg(distance_m=round(straight_line_m(a, b) * 1.25, 1), duration_s=60.0)
            for a, b in zip(points, points[1:], strict=False)
        ]
        return Route(
            points=points,
            coordinates=[(p.lon, p.lat) for p in points],
            distance_m=round(sum(x.distance_m for x in legs), 1),
            duration_s=round(sum(x.duration_s for x in legs), 1),
            legs=legs,
            approximate=False,
            source=ROUTE_SOURCE,
        )

    async def matrix(self, points: list[Point]) -> Matrix:
        self.calls.append(points)
        if self.down:
            return fallback_matrix(points, "routing_unavailable")
        distance = [[round(straight_line_m(a, b) * 1.25, 1) for b in points] for a in points]
        return Matrix(
            points=points,
            distance_m=distance,
            duration_s=[[round(d / (25 / 3.6), 1) for d in row] for row in distance],
            approximate=False,
            source=SourceRef(
                type="api_live",
                name="OSRM",
                url="https://router.project-osrm.org/table/v1/driving/",
                retrieved_at=NOW,
                status="verified",
                confidence="high",
            ),
        )


GOOD = None  # a FakePlanner reply: answer well, from the request
Answer = dict[str, Any]
Reply = str | LlmError | Callable[[Answer], Answer] | None


class FakePlanner:
    """A model that answers like a well-behaved Planner, from the request itself: each
    day's first two sights (morning and afternoon), lunch and dinner from its meal
    candidates, each tagged with a trip interest the place serves.

    Scripted replies go first, in order: a string is the model's raw text, an
    `LlmError` is raised, None (GOOD) answers well, and a function edits the good
    answer. It keeps every request, so tests can read exactly what was sent (the
    payload allowlist test does)."""

    name = "fake"
    model = "fake-planner"

    def __init__(self, *replies: Reply) -> None:
        self.replies = list(replies)
        self.requests: list[FakeRequest] = []

    async def generate_structured(
        self,
        messages: list[Message],
        output_schema: JsonSchema,
        options: GenerateOptions | None = None,
    ) -> LlmResponse:
        self.requests.append(FakeRequest(list(messages), output_schema, options))
        reply = self.replies.pop(0) if self.replies else GOOD
        if reply is GOOD:
            reply = json.dumps(good_answer(messages))
        elif callable(reply):
            reply = json.dumps(reply(good_answer(messages)))
        if isinstance(reply, LlmError):
            raise reply
        return LlmResponse(
            content=reply,
            finish_reason="stop",
            usage=Usage(self.name, self.model, input_tokens=900, output_tokens=300, latency_ms=5),
        )

    def payloads(self) -> list[dict[str, Any]]:
        """The JSON each request carried in its user message."""
        return [json.loads(r.messages[1].content) for r in self.requests]


def good_answer(messages: list[Message]) -> dict[str, Any]:
    payload = json.loads(messages[1].content)  # the request's user message
    interests = payload["trip"]["interests"]
    days = []
    for day in payload["days"]:
        sights, meals = day["candidates"][:2], day["meal_candidates"][:2]
        times = [("morning", "09:30"), ("afternoon", "15:00")]
        slots = [
            stop(
                slot,
                start,
                s["id"],
                next((t for t in s["interest_tags"] if t in interests), interests[0]),
            )
            for (slot, start), s in zip(times, sights, strict=False)
        ]
        meal_tag = "food" if "food" in interests else interests[0]
        meal_times = [("afternoon", "13:00"), ("evening", "19:30")]
        slots += [
            stop(slot, start, m["id"], meal_tag)
            for (slot, start), m in zip(meal_times, meals, strict=False)
        ]
        slots.sort(key=lambda s: s["start"])
        days.append({"day": day["day"], "title": "Old city walks", "slots": slots})
    return {"days": days}


def stop(slot: str, start: str, place_id: str, tag: str) -> dict[str, str]:
    return {
        "slot": slot,
        "place_id": place_id,
        "start": start,
        "why_tag": tag,
        "why": f"Fits your interest in {tag}",
    }


@dataclass
class Event:
    event: NodeEvent
    node: str
    message: str
    data: dict[str, Any] | None


@dataclass
class RecordingProgress:
    events: list[Event] = field(default_factory=list)

    async def node(
        self, event: NodeEvent, node: str, message: str, data: dict[str, Any] | None = None
    ) -> None:
        self.events.append(Event(event, node, message, data))

    def of(self, node: str) -> list[Event]:
        return [e for e in self.events if e.node == node]

    def kinds(self) -> list[tuple[str, NodeEvent]]:
        return [(e.node, e.event) for e in self.events]


@dataclass
class World:
    """Everything a run touches, so a test can change one part and look at another."""

    trip: Document = field(default_factory=trip_doc)
    trips: FakeTrips | None = None
    datasets: FakeDatasets = field(default_factory=FakeDatasets)
    places: FakePlaces = field(default_factory=FakePlaces)
    weather: FakeWeather = field(default_factory=FakeWeather)
    rates: FakeRates = field(default_factory=FakeRates)
    routing: FakeRouting = field(default_factory=FakeRouting)
    planner: FakePlanner = field(default_factory=FakePlanner)
    versions: FakeVersions = field(default_factory=FakeVersions)
    llm_calls: MemoryCallLog = field(default_factory=MemoryCallLog)
    progress: RecordingProgress = field(default_factory=RecordingProgress)
    now: datetime = NOW
    thread_id: str = "job-thread-1"
    job_id: str = "6b2a6f81c31166ece3d7cf23"
    regenerate: Regenerate | None = None  # T-205: a regeneration job
    wiki: Any = None  # T-207: a fake WikiSource, when a test wants descriptions
    stop_requested: Any = None  # T-208: async () -> bool, asked between nodes
    feedback: Any = None  # T-307: a FakeRatings, when a test wants learned signals
    similarity: Any = None  # ADR 0072: a fake Similarity, when a test wants semantic ranking

    web_search: Any = None  # ADR 0078: a fake web search, when a test wants web prices

    def __post_init__(self) -> None:
        # One store per world, so what a run writes (the current version) stays visible.
        self.trip_store = FakeTrips(self.trip)

    def services(self) -> Services:
        return Services(
            trips=self.trips or self.trip_store,
            versions=self.versions,
            destinations=self.datasets,
            places=self.places,
            weather=self.weather,
            rates=self.rates,
            routing=self.routing,
            llm=LlmClient(self.planner, self.llm_calls, clock=lambda: self.now),
            clock=lambda: self.now,
            default_radius_m=10_000,
            wiki=self.wiki,
            feedback=self.feedback,
            similarity=self.similarity,
            web_search=self.web_search,
        )

    def job(self, worker_try: int = 1) -> JobContext:
        return JobContext(
            job_id=self.job_id,
            user_id=self.trip["user_id"],
            trip_id=str(self.trip["_id"]),
            thread_id=self.thread_id,
            worker_try=worker_try,
            progress=self.progress,
            regenerate=self.regenerate,
            stop_requested=self.stop_requested,
        )

    def deps(self) -> PlanDeps:
        return PlanDeps(services=self.services(), job=self.job())

    def runtime(self) -> Runtime[PlanDeps]:
        """What LangGraph hands a node: the run's context."""
        return Runtime(context=self.deps())
