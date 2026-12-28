"""Travel distances, times and route lines via OSRM (DATA-04, MAP-06, T-114).

`OsrmRouting.matrix(points)` and `.route(points)` always return something usable:
OSRM's answer (`api_live`, confidence high), or, when OSRM fails, a straight-line
estimate that says so (`derived`, confidence low, `approximate=True`). The planner
carries on with the estimate (§9.2 "Cluster into days"); the map draws approximate
routes as dashed straight lines (MAP-06).

OSRM's demo server returns car routes whatever profile is asked for (A-03), so
OSRM is asked for driving only, and walking and transit times are derived from it
with the §8.3 rules in `leg()`. Every derived value is labelled and low confidence.
"""

import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.provenance import SourceRef
from app.integrations.base import Throttle, Unavailable, get_json
from app.integrations.cache import Cache, MongoCache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "osrm"
OSRM_NAME = "OSRM"
OSRM_LICENCE = "ODbL-1.0"  # routes are computed from OpenStreetMap data
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
MAX_POINTS = 100  # the demo server's table limit; callers send capped candidate lists

# §8.3 rules (assumption A-16: starting values, tuned from baseline results in M2).
WALKING_KMH = 4.5
TRANSIT_FACTOR = 1.5  # transit time = driving time × 1.5
STRAIGHT_LINE_FACTOR = 1.3  # road distance ≈ straight line × 1.3 when OSRM fails
# Needed only when OSRM fails: a city driving speed for the straight-line estimate.
# Not in the blueprint; chosen in ADR 0007 and tuned with the A-16 values.
FALLBACK_DRIVING_KMH = 20.0

LegMode = Literal["walk", "transit", "taxi"]


class Point(BaseModel):
    model_config = ConfigDict(frozen=True)

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Matrix(BaseModel):
    """Driving distance (m) and time (s) from every point to every other point."""

    points: list[Point]
    distance_m: list[list[float]]
    duration_s: list[list[float]]
    # Pairs OSRM could not route (e.g. an island); their cells hold straight-line estimates.
    approximate_pairs: list[tuple[int, int]] = []
    approximate: bool  # True when the whole matrix is a straight-line estimate
    source: SourceRef


class RouteLeg(BaseModel):
    distance_m: float
    duration_s: float


class Route(BaseModel):
    """A drivable line through the points in order, for the map (MAP-02)."""

    points: list[Point]
    coordinates: list[tuple[float, float]]  # [lon, lat] pairs, GeoJSON LineString order
    distance_m: float
    duration_s: float
    legs: list[RouteLeg]
    approximate: bool  # True: draw dashed and label "approximate" (MAP-06)
    source: SourceRef


class Sourced(BaseModel):
    value: float
    source: SourceRef


class Leg(BaseModel):
    """One hop between two stops, as the itinerary stores it (§12.4 leg_from_previous)."""

    mode: LegMode
    km: Sourced
    min: Sourced


# --- Straight-line estimates ------------------------------------------------------------


def straight_line_m(a: Point, b: Point) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlon = lat2 - lat1, math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _estimate(a: Point, b: Point) -> tuple[float, float]:
    """(distance m, driving s) when OSRM has no answer."""
    distance = straight_line_m(a, b) * STRAIGHT_LINE_FACTOR
    return distance, distance / (FALLBACK_DRIVING_KMH / 3.6)


def _straight_line_source(reason: str) -> SourceRef:
    return SourceRef(
        type="derived",
        name="Straight-line estimate",
        status="estimated",
        confidence="low",
        reason=reason,  # why OSRM was not used, e.g. routing_unavailable
    )


def _osrm_source(url: str, retrieved_at: datetime) -> SourceRef:
    return SourceRef(
        type="api_live",
        name=OSRM_NAME,
        url=url,
        retrieved_at=retrieved_at,
        status="verified",
        confidence="high",
        licence=OSRM_LICENCE,
        attribution=OSM_ATTRIBUTION,
    )


def fallback_matrix(points: list[Point], reason: str) -> Matrix:
    distance, duration = [], []
    for a in points:
        row = [_estimate(a, b) if a != b else (0.0, 0.0) for b in points]
        distance.append([round(d, 1) for d, _ in row])
        duration.append([round(t, 1) for _, t in row])
    return Matrix(
        points=points,
        distance_m=distance,
        duration_s=duration,
        approximate=True,
        source=_straight_line_source(reason),
    )


def fallback_route(points: list[Point], reason: str) -> Route:
    legs = []
    for a, b in zip(points, points[1:], strict=False):
        d, t = _estimate(a, b)
        legs.append(RouteLeg(distance_m=round(d, 1), duration_s=round(t, 1)))
    return Route(
        points=points,
        coordinates=[(p.lon, p.lat) for p in points],  # straight segments between stops
        distance_m=round(sum(leg.distance_m for leg in legs), 1),
        duration_s=round(sum(leg.duration_s for leg in legs), 1),
        legs=legs,
        approximate=True,
        source=_straight_line_source(reason),
    )


# --- Legs by mode (§8.3) -----------------------------------------------------------------


def travel_minutes(distance_m: float, driving_s: float, mode: LegMode) -> float:
    """Minutes for one hop by `mode` (§8.3): taxi drives; walking is distance ÷ 4.5 km/h;
    transit is driving time × 1.5. `leg()` labels the result; planning uses it raw."""
    if mode == "taxi":
        return driving_s / 60
    if mode == "walk":
        return distance_m / 1000 / WALKING_KMH * 60
    return driving_s * TRANSIT_FACTOR / 60


def leg(matrix: Matrix, i: int, j: int, mode: LegMode) -> Leg:
    """Distance and minutes from stop i to stop j by `mode`.

    Taxi uses OSRM's driving time as measured. Walking is distance ÷ 4.5 km/h and
    transit is driving time × 1.5 (no public-transit routing is claimed, D-11):
    both `derived`, confidence low, with the matrix value they came from as input.
    """
    distance = matrix.distance_m[i][j]
    driving = matrix.duration_s[i][j]
    cell_source = (
        _straight_line_source("no_route")
        if (i, j) in matrix.approximate_pairs and not matrix.approximate
        else matrix.source
    )
    km = Sourced(value=round(distance / 1000, 2), source=cell_source)
    minutes = travel_minutes(distance, driving, mode)
    if mode == "taxi":
        return Leg(mode=mode, km=km, min=Sourced(value=round(minutes, 1), source=cell_source))
    rule = (
        f"distance ÷ {WALKING_KMH} km/h" if mode == "walk" else f"driving time × {TRANSIT_FACTOR}"
    )
    derived = SourceRef(
        type="derived",
        name=f"Calculated: {rule}",
        status="estimated",
        confidence="low",
        inputs=[cell_source],
    )
    return Leg(mode=mode, km=km, min=Sourced(value=round(minutes, 1), source=derived))


# --- OSRM's answers, validated before use ---------------------------------------------


class _Table(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str
    durations: list[list[float | None]] | None = None
    distances: list[list[float | None]] | None = None


class _Geometry(BaseModel):
    type: Literal["LineString"]
    coordinates: list[tuple[float, float]]


class _Leg(BaseModel):
    model_config = ConfigDict(extra="ignore")

    distance: float
    duration: float


class _Route(BaseModel):
    model_config = ConfigDict(extra="ignore")

    distance: float
    duration: float
    geometry: _Geometry
    legs: list[_Leg]


class _RouteResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str
    routes: list[_Route] = []


def _coords(points: list[Point]) -> str:
    return ";".join(f"{p.lon:.6f},{p.lat:.6f}" for p in points)


def _square(rows: list[list[float | None]] | None, n: int) -> bool:
    return rows is not None and len(rows) == n and all(len(r) == n for r in rows)


class OsrmRouting:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        cache: Cache,
        settings: Settings,
        throttle: Throttle | None = None,
    ) -> None:
        self._client = client
        self._cache = cache
        self._settings = settings
        self._throttle = throttle or Throttle(settings.osrm_min_interval_s)

    async def matrix(self, points: list[Point]) -> Matrix:
        points = self._check(points)
        if len(points) < 2:
            return Matrix(
                points=points,
                distance_m=[[0.0]] * len(points),
                duration_s=[[0.0]] * len(points),
                approximate=False,
                source=_osrm_source(self._settings.osrm_base_url, _now()),
            )
        key = cache_key(PROVIDER, {"kind": "table", "points": _coords(points)})
        cached = await self._cached(key, Matrix)
        if cached is not None:
            return cached

        url = f"{self._base}/table/v1/driving/{_coords(points)}"
        raw = await self._get(url, [("annotations", "duration,distance")])
        if isinstance(raw, Unavailable):
            return fallback_matrix(points, "routing_unavailable")
        try:
            table = _Table.model_validate(raw)
        except ValidationError:
            table = None
        n = len(points)
        if (
            table is None
            or table.code != "Ok"
            or not _square(table.distances, n)
            or not _square(table.durations, n)
        ):
            logger.warning("routing_bad_response", extra={"kind": "table"})
            return fallback_matrix(points, "routing_unavailable")

        distance: list[list[float]] = []
        duration: list[list[float]] = []
        approximate_pairs: list[tuple[int, int]] = []
        for i, a in enumerate(points):
            d_row, t_row = [], []
            for j, b in enumerate(points):
                d = table.distances[i][j]  # type: ignore[index]
                t = table.durations[i][j]  # type: ignore[index]
                if d is None or t is None:  # OSRM found no road between these two
                    d, t = _estimate(a, b)
                    approximate_pairs.append((i, j))
                d_row.append(round(d, 1))
                t_row.append(round(t, 1))
            distance.append(d_row)
            duration.append(t_row)
        result = Matrix(
            points=points,
            distance_m=distance,
            duration_s=duration,
            approximate_pairs=approximate_pairs,
            approximate=False,
            source=_osrm_source(url, _now()),
        )
        await self._store(key, result)
        return result

    async def route(self, points: list[Point]) -> Route:
        points = self._check(points)
        if len(points) < 2:
            raise ValueError("A route needs at least two points.")
        key = cache_key(PROVIDER, {"kind": "route", "points": _coords(points)})
        cached = await self._cached(key, Route)
        if cached is not None:
            return cached

        url = f"{self._base}/route/v1/driving/{_coords(points)}"
        raw = await self._get(url, [("overview", "full"), ("geometries", "geojson")])
        if isinstance(raw, Unavailable):
            return fallback_route(points, "routing_unavailable")
        try:
            response = _RouteResponse.model_validate(raw)
        except ValidationError:
            response = None
        if (
            response is None
            or response.code != "Ok"
            or not response.routes
            or len(response.routes[0].legs) != len(points) - 1
        ):
            logger.warning("routing_bad_response", extra={"kind": "route"})
            return fallback_route(points, "routing_unavailable")

        best = response.routes[0]
        result = Route(
            points=points,
            coordinates=best.geometry.coordinates,
            distance_m=round(best.distance, 1),
            duration_s=round(best.duration, 1),
            legs=[
                RouteLeg(distance_m=round(x.distance, 1), duration_s=round(x.duration, 1))
                for x in best.legs
            ],
            approximate=False,
            source=_osrm_source(url, _now()),
        )
        await self._store(key, result)
        return result

    # --- helpers ---

    @property
    def _base(self) -> str:
        return self._settings.osrm_base_url.rstrip("/")

    @staticmethod
    def _check(points: list[Point]) -> list[Point]:
        if len(points) > MAX_POINTS:
            raise ValueError(f"At most {MAX_POINTS} points per request.")
        # Round to ~1 m so the same stops always hit the same cache entry.
        return [Point(lat=round(p.lat, 5), lon=round(p.lon, 5)) for p in points]

    async def _get(self, url: str, params: list[tuple[str, str]]) -> Any | Unavailable:
        raw = await get_json(
            self._client,
            url,
            provider=PROVIDER,
            params=params,
            timeout_s=self._settings.osrm_timeout_s,
            retries=self._settings.adapter_retries,
            backoff_s=self._settings.adapter_backoff_s,
            throttle=self._throttle,
        )
        if isinstance(raw, Unavailable):
            logger.warning("routing_unavailable", extra={"reason": raw.reason})
        return raw

    async def _cached[T: BaseModel](self, key: str, model: type[T]) -> T | None:
        value = await self._cache.get(key)
        if value is None:
            return None
        try:
            return model.model_validate(value)
        except ValidationError:
            logger.warning("routing_cache_entry_invalid")
            return None

    async def _store(self, key: str, result: BaseModel) -> None:
        # Only OSRM answers are cached; a fallback is retried next time.
        await self._cache.set(
            key,
            provider=PROVIDER,
            value=result.model_dump(mode="json"),
            ttl=timedelta(days=self._settings.routing_cache_ttl_days),
        )


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


# --- FastAPI dependency (the planner uses the class directly) ---------------------------


def get_routing(request: Request, db: DbDep, settings: SettingsDep) -> OsrmRouting:
    return OsrmRouting(
        client=request.app.state.http,
        cache=MongoCache(db),
        settings=settings,
        throttle=request.app.state.osrm_throttle,
    )


RoutingDep = Annotated[OsrmRouting, Depends(get_routing)]
