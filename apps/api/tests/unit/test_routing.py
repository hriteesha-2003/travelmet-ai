"""T-114 check: the OSRM adapter with mocked HTTP (respx). A mocked failure returns the
straight-line fallback with low confidence, labelled approximate (DATA-04, MAP-06).

OSRM answers here are hand-made in OSRM's JSON shape, not recorded data.
"""

import asyncio
import re
from datetime import timedelta
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.integrations.base import make_http_client
from app.integrations.cache import NoCache
from app.integrations.routing import (
    FALLBACK_DRIVING_KMH,
    STRAIGHT_LINE_FACTOR,
    Matrix,
    OsrmRouting,
    Point,
    Route,
    fallback_matrix,
    leg,
    straight_line_m,
)

BASE = "https://osrm.test"
TABLE = re.compile(rf"{BASE}/table/v1/driving/.*")
ROUTE = re.compile(rf"{BASE}/route/v1/driving/.*")
SETTINGS = Settings(
    app_env="test",
    osrm_base_url=BASE,
    adapter_backoff_s=0,
    osrm_min_interval_s=0,
    contact_email="ops@travelmet.test",
)
# Hawa Mahal, Albert Hall, Amer Fort (Jaipur).
HAWA = Point(lat=26.9239, lon=75.8267)
ALBERT = Point(lat=26.9117, lon=75.8195)
AMER = Point(lat=26.9855, lon=75.8513)
STOPS = [HAWA, ALBERT, AMER]

TABLE_OK = {
    "code": "Ok",
    "distances": [[0, 2474.2, 7213.5], [2488.0, 0, 9701.5], [7595.8, 9259.6, 0]],
    "durations": [[0, 194.1, 560.2], [201.3, 0, 742.0], [580.4, 720.9, 0]],
}
ROUTE_OK = {
    "code": "Ok",
    "routes": [
        {
            "distance": 12175.7,
            "duration": 936.1,
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [75.8267, 26.9239],
                    [75.823, 26.918],
                    [75.8195, 26.9117],
                    [75.84, 26.95],
                    [75.8513, 26.9855],
                ],
            },
            "legs": [
                {"distance": 2474.2, "duration": 194.1},
                {"distance": 9701.5, "duration": 742.0},
            ],
        }
    ],
}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class MemoryCache:
    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}
        self.ttls: list[timedelta] = []

    async def get(self, key: str) -> Any | None:
        return self.entries.get(key)

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.entries[key] = value
        self.ttls.append(ttl)


async def table(points: list[Point] = STOPS, cache: Any = None) -> Matrix:
    async with make_http_client(SETTINGS) as client:
        return await OsrmRouting(client=client, cache=cache or NoCache(), settings=SETTINGS).matrix(
            points
        )


async def route(points: list[Point] = STOPS, cache: Any = None) -> Route:
    async with make_http_client(SETTINGS) as client:
        return await OsrmRouting(client=client, cache=cache or NoCache(), settings=SETTINGS).route(
            points
        )


# --- OSRM answers ------------------------------------------------------------------------


@respx.mock
def test_matrix_from_osrm_is_live_and_high_confidence() -> None:
    respx.get(TABLE).respond(json=TABLE_OK)
    m = run(table())

    assert m.distance_m[0][1] == 2474.2 and m.duration_s[1][2] == 742.0
    assert not m.approximate and m.approximate_pairs == []
    assert m.source.type == "api_live" and m.source.name == "OSRM"
    assert m.source.confidence == "high" and m.source.status == "verified"
    assert m.source.attribution == "© OpenStreetMap contributors"
    assert m.source.retrieved_at is not None


@respx.mock
def test_requests_are_well_formed_and_polite() -> None:
    t = respx.get(TABLE).respond(json=TABLE_OK)
    r = respx.get(ROUTE).respond(json=ROUTE_OK)
    run(table())
    run(route())

    coords = "75.826700,26.923900;75.819500,26.911700;75.851300,26.985500"
    assert t.calls.last.request.url.path == f"/table/v1/driving/{coords}"
    assert t.calls.last.request.url.params["annotations"] == "duration,distance"
    assert r.calls.last.request.url.path == f"/route/v1/driving/{coords}"
    assert r.calls.last.request.url.params["geometries"] == "geojson"
    assert r.calls.last.request.url.params["overview"] == "full"
    assert t.calls.last.request.headers["User-Agent"] == "TravelmetAI/0.1.0 (+ops@travelmet.test)"
    assert t.calls.last.request.extensions["timeout"]["read"] == SETTINGS.osrm_timeout_s


@respx.mock
def test_route_geometry_and_legs_from_osrm() -> None:
    respx.get(ROUTE).respond(json=ROUTE_OK)
    r = run(route())

    assert not r.approximate and r.source.type == "api_live"
    assert r.coordinates[0] == (75.8267, 26.9239) and len(r.coordinates) == 5
    assert [x.distance_m for x in r.legs] == [2474.2, 9701.5]
    assert (r.distance_m, r.duration_s) == (12175.7, 936.1)


# --- Failures: the T-114 check -----------------------------------------------------------


FAILURES = [
    httpx.ReadTimeout("slow"),
    httpx.ConnectError("no route to host"),
    httpx.Response(503),
    httpx.Response(429),
    httpx.Response(400, json={"code": "InvalidQuery"}),
    httpx.Response(200, text="<html>maintenance</html>"),
    httpx.Response(200, json={"code": "NoTable"}),
    httpx.Response(200, json={"code": "Ok", "distances": [[0]], "durations": [[0]]}),  # wrong size
]


@respx.mock
@pytest.mark.parametrize("failure", FAILURES)
def test_mocked_failure_returns_straight_line_matrix_with_low_confidence(failure: Any) -> None:
    respx.get(TABLE).mock(side_effect=lambda request: _raise_or(failure))
    m = run(table())

    assert m.approximate
    assert m.source.type == "derived" and m.source.confidence == "low"
    assert m.source.status == "estimated" and m.source.reason == "routing_unavailable"
    assert m.source.name == "Straight-line estimate"
    expected = straight_line_m(HAWA, ALBERT) * STRAIGHT_LINE_FACTOR
    assert m.distance_m[0][1] == pytest.approx(expected, abs=0.1)
    assert m.duration_s[0][1] == pytest.approx(expected / (FALLBACK_DRIVING_KMH / 3.6), abs=0.1)
    assert [m.distance_m[i][i] for i in range(3)] == [0, 0, 0]


@respx.mock
@pytest.mark.parametrize("failure", FAILURES)
def test_mocked_failure_returns_approximate_route_for_dashed_lines(failure: Any) -> None:
    respx.get(ROUTE).mock(side_effect=lambda request: _raise_or(failure))
    r = run(route())

    assert r.approximate  # MAP-06: dashed straight line labelled "approximate"
    assert r.source.confidence == "low" and r.source.type == "derived"
    assert r.coordinates == [(p.lon, p.lat) for p in STOPS]  # straight segments only
    assert len(r.legs) == 2
    assert r.distance_m == pytest.approx(sum(x.distance_m for x in r.legs), abs=0.2)


def _raise_or(failure: Exception | httpx.Response) -> httpx.Response:
    if isinstance(failure, Exception):
        raise failure
    return failure


@respx.mock
def test_timeouts_are_retried_twice_before_falling_back() -> None:
    t = respx.get(TABLE).mock(side_effect=httpx.ReadTimeout("slow"))
    assert run(table()).approximate
    assert t.call_count == 3


@respx.mock
def test_a_busy_server_can_recover_on_retry() -> None:
    respx.get(TABLE).mock(side_effect=[httpx.Response(503), httpx.Response(200, json=TABLE_OK)])
    assert not run(table()).approximate


@respx.mock
def test_unroutable_pairs_get_labelled_estimates_inside_a_live_matrix() -> None:
    answer = {
        **TABLE_OK,
        "distances": [[0, None, 7213.5], [None, 0, 9701.5], [7595.8, 9259.6, 0]],
        "durations": [[0, None, 560.2], [None, 0, 742.0], [580.4, 720.9, 0]],
    }
    respx.get(TABLE).respond(json=answer)
    m = run(table())

    assert not m.approximate and m.approximate_pairs == [(0, 1), (1, 0)]
    assert m.distance_m[0][1] == pytest.approx(
        straight_line_m(HAWA, ALBERT) * STRAIGHT_LINE_FACTOR, abs=0.1
    )
    assert leg(m, 0, 1, "taxi").km.source.confidence == "low"
    assert leg(m, 0, 2, "taxi").km.source.confidence == "high"


# --- Legs by mode (§8.3) -------------------------------------------------------------------


def _live() -> Matrix:
    return Matrix.model_validate(
        {
            "points": [p.model_dump() for p in STOPS],
            **{"distance_m": TABLE_OK["distances"], "duration_s": TABLE_OK["durations"]},
            "approximate": False,
            "source": {
                "type": "api_live",
                "name": "OSRM",
                "status": "verified",
                "confidence": "high",
            },
        }
    )


def test_taxi_leg_uses_osrm_driving_time() -> None:
    x = leg(_live(), 0, 1, "taxi")
    assert (x.km.value, x.min.value) == (2.47, 3.2)
    assert x.km.source.type == x.min.source.type == "api_live"


def test_walking_leg_is_distance_over_4_5_kmh_and_labelled() -> None:
    x = leg(_live(), 0, 1, "walk")
    assert x.min.value == round(2474.2 / 1000 / 4.5 * 60, 1)  # 33.0 min
    assert x.km.source.type == "api_live"  # the distance is OSRM's
    assert x.min.source.type == "derived" and x.min.source.confidence == "low"
    assert x.min.source.name == "Calculated: distance ÷ 4.5 km/h"
    assert x.min.source.inputs[0].name == "OSRM"


def test_transit_leg_is_driving_time_times_1_5_and_labelled() -> None:
    x = leg(_live(), 1, 2, "transit")
    assert x.min.value == round(742.0 * 1.5 / 60, 1)
    assert x.min.source.name == "Calculated: driving time × 1.5"
    assert x.min.source.confidence == "low"


def test_legs_from_a_fallback_matrix_are_all_low_confidence() -> None:
    m = fallback_matrix(STOPS, "routing_unavailable")
    for mode in ("walk", "transit", "taxi"):
        x = leg(m, 0, 2, mode)
        assert x.km.source.confidence == "low"
        assert x.min.source.confidence == "low"


# --- Edges, caching -----------------------------------------------------------------------


def test_one_point_needs_no_request_and_routes_need_two() -> None:
    m = run(table([HAWA]))
    assert m.distance_m == [[0.0]] and not m.approximate
    with pytest.raises(ValueError):
        run(route([HAWA]))


def test_too_many_points_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        run(table([HAWA] * 101))


@respx.mock
def test_osrm_answers_are_cached_and_fallbacks_are_not() -> None:
    t = respx.get(TABLE).mock(
        side_effect=[httpx.Response(503)] * 3 + [httpx.Response(200, json=TABLE_OK)]
    )
    cache = MemoryCache()
    assert run(table(cache=cache)).approximate
    assert cache.entries == {}  # a fallback is not remembered
    first = run(table(cache=cache))
    again = run(table([Point(lat=26.923901, lon=75.826701), ALBERT, AMER], cache=cache))
    assert not first.approximate and again == first  # ~1 m away: same entry
    assert t.call_count == 4
    assert cache.ttls == [timedelta(days=SETTINGS.routing_cache_ttl_days)]


@respx.mock
def test_a_corrupt_cache_entry_falls_back_to_osrm() -> None:
    r = respx.get(ROUTE).respond(json=ROUTE_OK)
    cache = MemoryCache()
    run(route(cache=cache))
    cache.entries[next(iter(cache.entries))] = {"broken": True}
    assert not run(route(cache=cache)).approximate
    assert r.call_count == 2


def test_points_are_validated() -> None:
    with pytest.raises(ValueError):
        Point(lat=91, lon=0)
