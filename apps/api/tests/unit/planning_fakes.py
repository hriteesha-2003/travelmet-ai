"""Fakes for the planning graph's services (app/planning/deps.py), and builders for
the data they return.

Curated data is the real Jaipur dataset and shared defaults from data/destinations,
so the cost and duration tests check the values a user would see. Places are
made up here, shaped like the Overpass adapter's output.
"""

import asyncio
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
from app.integrations.routing import Matrix, Point, fallback_matrix, straight_line_m
from app.integrations.weather import DayWeather, Weather, WeatherResult, forecast_source
from app.integrations.weather import unavailable as no_weather
from app.modules.destinations.dataset import (
    DATA_DIR,
    Dataset,
    Defaults,
    load_dataset,
    load_defaults,
)
from app.planning.deps import PlanDeps, Services
from app.planning.workflow import JobContext, NodeEvent

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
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
        place("osm:node/1496872519", "Albert Hall Museum", "museum", also_ids=["osm:node/9"]),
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
        self.calls: list[list[Point]] = []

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
    progress: RecordingProgress = field(default_factory=RecordingProgress)
    now: datetime = NOW
    thread_id: str = "job-thread-1"

    def services(self) -> Services:
        return Services(
            trips=self.trips or FakeTrips(self.trip),
            destinations=self.datasets,
            places=self.places,
            weather=self.weather,
            rates=self.rates,
            routing=self.routing,
            clock=lambda: self.now,
            default_radius_m=10_000,
        )

    def job(self, worker_try: int = 1) -> JobContext:
        return JobContext(
            job_id="6b2a6f81c31166ece3d7cf23",
            user_id=self.trip["user_id"],
            trip_id=str(self.trip["_id"]),
            thread_id=self.thread_id,
            worker_try=worker_try,
            progress=self.progress,
        )

    def deps(self) -> PlanDeps:
        return PlanDeps(services=self.services(), job=self.job())

    def runtime(self) -> Runtime[PlanDeps]:
        """What LangGraph hands a node: the run's context."""
        return Runtime(context=self.deps())
