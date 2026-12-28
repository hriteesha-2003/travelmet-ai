"""T-107 check: the Photon adapter with mocked HTTP (respx). Success, timeout, empty,
plus retries, bad answers, caching, de-duplication and time zones (DATA-01, DATA-08).

Photon responses here are hand-made in Photon's GeoJSON shape, not recorded data.
"""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.integrations.base import Throttle, Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.geocoding import LAYERS, PhotonGeocoder, Place

BASE = "https://photon.test"
SEARCH = f"{BASE}/api/"
SETTINGS = Settings(
    app_env="test",
    photon_base_url=BASE,
    adapter_backoff_s=0,
    photon_min_interval_s=0,
    contact_email="ops@travelmet.test",
    geocoding_fallback=False,  # Photon's own behaviour; the fallback is tested at the end
)


def feature(
    name: str | None,
    lon: float,
    lat: float,
    *,
    osm: tuple[str, int] | None = ("R", 1),
    **props: Any,
) -> dict[str, Any]:
    properties: dict[str, Any] = {"name": name, **props}
    if osm:
        properties.update(osm_type=osm[0], osm_id=osm[1])
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": properties,
    }


KOLKATA = feature(
    "Kolkata",
    88.36,
    22.57,
    osm=("R", 1950063),
    country="India",
    countrycode="in",
    state="West Bengal",
    type="city",
)
JAIPUR = feature(
    "Jaipur", 75.79, 26.91, osm=("R", 1950020), country="India", countrycode="IN", state="Rajasthan"
)


def collection(*features: dict[str, Any]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


class FakeTimeZones:
    def __init__(self, zone: str | None = "Asia/Kolkata") -> None:
        self.zone = zone
        self.calls: list[tuple[float, float]] = []

    async def at(self, *, lat: float, lon: float) -> str | None:
        self.calls.append((lat, lon))
        return self.zone


class MemoryCache:
    """Same contract as MongoCache, including expiry, without a database."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[Any, datetime]] = {}

    async def get(self, key: str) -> Any | None:
        hit = self.entries.get(key)
        return hit[0] if hit and hit[1] > datetime.now(UTC) else None

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.entries[key] = (value, datetime.now(UTC) + ttl)


async def search(
    query: str,
    *,
    cache: Any = None,
    zones: FakeTimeZones | None = None,
    settings: Settings = SETTINGS,
    **kw: Any,
) -> list[Place] | Unavailable:
    async with make_http_client(settings) as client:
        geocoder = PhotonGeocoder(
            client=client,
            cache=cache if cache is not None else NoCache(),
            time_zones=zones or FakeTimeZones(),
            settings=settings,
        )
        return await geocoder.search(query, **kw)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- success -------------------------------------------------------------------------------


@respx.mock
def test_success_returns_places_with_coordinates_country_and_time_zone() -> None:
    respx.get(SEARCH).respond(json=collection(KOLKATA))

    result = run(search("Kolkata"))

    assert isinstance(result, list) and len(result) == 1
    place = result[0]
    assert (place.name, place.region, place.country, place.country_code) == (
        "Kolkata",
        "West Bengal",
        "India",
        "IN",
    )
    assert (place.lat, place.lon) == (22.57, 88.36)  # GeoJSON [lon, lat] read the right way
    assert place.kind == "city"
    assert place.osm_id == "R1950063"
    assert place.time_zone.value == "Asia/Kolkata"


@respx.mock
def test_every_result_carries_its_sources() -> None:
    respx.get(SEARCH).respond(json=collection(KOLKATA))

    place = run(search("Kolkata"))[0]

    assert place.source.type == "api_live"
    assert place.source.status == "verified"
    assert place.source.confidence == "high"
    assert place.source.url == "https://www.openstreetmap.org/relation/1950063"
    assert place.source.attribution == "© OpenStreetMap contributors"
    assert place.source.retrieved_at is not None
    tz = place.time_zone.source
    assert tz.type == "derived" and tz.licence == "ODbL-1.0"
    assert tz.inputs == [place.source]  # computed from Photon's coordinates


@respx.mock
def test_request_is_polite_and_well_formed() -> None:
    route = respx.get(SEARCH).respond(json=collection())

    run(search("  New   Delhi ", limit=3))

    request = route.calls.last.request
    assert request.url.params["q"] == "New Delhi"
    assert request.url.params["limit"] == "3"
    assert request.url.params["lang"] == "en"
    assert request.url.params.get_list("layer") == list(LAYERS)
    assert request.headers["user-agent"] == "TravelmetAI/0.1.0 (+ops@travelmet.test)"


@respx.mock
def test_unknown_time_zone_is_marked_unavailable_with_a_reason() -> None:
    respx.get(SEARCH).respond(json=collection(KOLKATA))

    place = run(search("Kolkata", zones=FakeTimeZones(zone=None)))[0]

    assert place.time_zone.value is None
    assert place.time_zone.source.status == "unavailable"
    assert place.time_zone.source.reason == "no_time_zone"


# --- empty ---------------------------------------------------------------------------------


@respx.mock
def test_no_matches_is_an_empty_list_not_an_error() -> None:
    respx.get(SEARCH).respond(json=collection())

    assert run(search("Xyzzyville")) == []


@respx.mock
@pytest.mark.parametrize("query", ["", " ", "a", "  b  "])
def test_too_short_queries_return_empty_without_calling_photon(query: str) -> None:
    route = respx.get(SEARCH).respond(json=collection(KOLKATA))

    assert run(search(query)) == []
    assert route.call_count == 0


@respx.mock
def test_results_without_a_name_or_with_bad_coordinates_are_skipped() -> None:
    respx.get(SEARCH).respond(
        json=collection(
            feature(None, 1, 1, osm=("N", 5)),
            feature("Nowhere", 200, 95, osm=("N", 6)),
            JAIPUR,
        )
    )

    result = run(search("jai"))

    assert [p.name for p in result] == ["Jaipur"]


@respx.mock
def test_duplicate_osm_objects_are_merged() -> None:
    respx.get(SEARCH).respond(json=collection(JAIPUR, JAIPUR))

    assert len(run(search("Jaipur"))) == 1


# --- timeout and failures --------------------------------------------------------------------


@respx.mock
def test_timeout_after_two_retries_is_a_typed_unavailable() -> None:
    route = respx.get(SEARCH).mock(side_effect=httpx.ReadTimeout("slow"))

    result = run(search("Kolkata"))

    assert result == Unavailable(
        "photon", "geocoding_unavailable", "photon did not answer in time."
    )
    assert route.call_count == 3  # first try + 2 retries (§13.3)


@respx.mock
def test_requests_use_the_configured_timeout() -> None:
    route = respx.get(SEARCH).respond(json=collection())

    run(search("Kolkata"))

    timeouts = route.calls.last.request.extensions["timeout"]
    assert timeouts["read"] == 8.0


@respx.mock
def test_server_errors_are_retried_and_can_recover() -> None:
    route = respx.get(SEARCH)
    route.side_effect = [httpx.Response(503), httpx.Response(200, json=collection(KOLKATA))]

    result = run(search("Kolkata"))

    assert isinstance(result, list) and result[0].name == "Kolkata"
    assert route.call_count == 2


@respx.mock
def test_client_errors_are_not_retried() -> None:
    route = respx.get(SEARCH).respond(400)

    result = run(search("Kolkata"))

    assert isinstance(result, Unavailable) and result.reason == "geocoding_unavailable"
    assert route.call_count == 1


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, json=collection({"geometry": {"type": "Polygon"}})),
    ],
    ids=["not-json", "wrong-shape", "bad-feature"],
)
def test_malformed_answers_are_unavailable_not_exceptions(response: httpx.Response) -> None:
    respx.get(SEARCH).mock(return_value=response)

    result = run(search("Kolkata"))

    assert isinstance(result, Unavailable)
    assert result.reason == "geocoding_unavailable"


@respx.mock
def test_connection_errors_never_raise() -> None:
    respx.get(SEARCH).mock(side_effect=httpx.ConnectError("no route"))

    result = run(search("Kolkata"))

    assert isinstance(result, Unavailable)


# --- cache ----------------------------------------------------------------------------------


@respx.mock
def test_repeat_searches_are_served_from_the_cache() -> None:
    route = respx.get(SEARCH).respond(json=collection(KOLKATA))
    cache = MemoryCache()

    first = run(search("Kolkata", cache=cache))
    second = run(search("  KOLKATA ", cache=cache))  # same search, normalised

    assert route.call_count == 1
    assert first == second
    (_, expires_at), *_ = cache.entries.values()
    assert expires_at - datetime.now(UTC) > timedelta(days=29)  # 30-day TTL (§11.1)


@respx.mock
def test_empty_results_are_cached_too() -> None:
    route = respx.get(SEARCH).respond(json=collection())
    cache = MemoryCache()

    run(search("Xyzzyville", cache=cache))
    run(search("Xyzzyville", cache=cache))

    assert route.call_count == 1


@respx.mock
def test_failures_are_not_cached() -> None:
    route = respx.get(SEARCH)
    route.side_effect = [httpx.ReadTimeout("slow")] * 3 + [
        httpx.Response(200, json=collection(KOLKATA))
    ]
    cache = MemoryCache()

    assert isinstance(run(search("Kolkata", cache=cache)), Unavailable)
    assert isinstance(run(search("Kolkata", cache=cache)), list)
    assert route.call_count == 4


@respx.mock
def test_a_corrupt_cache_entry_falls_back_to_photon() -> None:
    route = respx.get(SEARCH).respond(json=collection(KOLKATA))
    cache = MemoryCache()
    run(search("Kolkata", cache=cache))
    for key, (_, expiry) in list(cache.entries.items()):
        cache.entries[key] = ([{"name": "broken"}], expiry)

    result = run(search("Kolkata", cache=cache))

    assert isinstance(result, list) and result[0].name == "Kolkata"
    assert route.call_count == 2


# --- throttle --------------------------------------------------------------------------------


def test_throttle_spaces_out_requests() -> None:
    async def three_waits() -> float:
        throttle = Throttle(0.05)
        started = time.monotonic()
        for _ in range(3):
            await throttle.wait()
        return time.monotonic() - started

    assert run(three_waits()) >= 0.1  # first is immediate, then two gaps of 50 ms


# --- ADR 0074: Open-Meteo when Photon fails ------------------------------------------------

FALLBACK = Settings(**{**SETTINGS.model_dump(), "geocoding_fallback": True})
OPEN_METEO = "https://geocoding-api.open-meteo.com/v1/search"
SRINAGAR = {
    "name": "Srinagar",
    "latitude": 34.08565,
    "longitude": 74.80555,
    "country_code": "IN",
    "country": "India",
    "admin1": "Jammu and Kashmir",
    "timezone": "Asia/Kolkata",
}


@pytest.fixture(autouse=True)
def photon_up() -> None:
    from app.integrations import geocoding

    geocoding._photon_down_until.clear()


@respx.mock
def test_when_photon_fails_open_meteo_answers_with_its_source() -> None:
    respx.get(SEARCH).respond(403)
    respx.get(OPEN_METEO).respond(json={"results": [SRINAGAR]})

    (srinagar,) = run(search("srin", settings=FALLBACK))

    assert (srinagar.name, srinagar.region, srinagar.country_code) == (
        "Srinagar",
        "Jammu and Kashmir",
        "IN",
    )
    assert (srinagar.lat, srinagar.lon) == (34.08565, 74.80555)
    assert srinagar.time_zone.value == "Asia/Kolkata"
    assert srinagar.source.name == "Open-Meteo geocoding (GeoNames data)"
    assert srinagar.source.licence == "CC-BY-4.0"


@respx.mock
def test_after_a_failure_photon_is_skipped_so_searches_stay_fast() -> None:
    photon = respx.get(SEARCH).respond(403)
    respx.get(OPEN_METEO).respond(json={"results": [SRINAGAR]})
    run(search("srin", settings=FALLBACK))
    asked = photon.call_count

    run(search("srina", settings=FALLBACK))

    assert photon.call_count == asked  # straight to Open-Meteo during the cooldown


@respx.mock
def test_with_both_down_the_search_is_unavailable() -> None:
    respx.get(SEARCH).respond(403)
    respx.get(OPEN_METEO).respond(503)
    found = run(search("srin", settings=FALLBACK))
    assert isinstance(found, Unavailable) and found.reason == "geocoding_unavailable"


@respx.mock
def test_no_open_meteo_match_is_an_empty_list() -> None:
    respx.get(SEARCH).respond(403)
    respx.get(OPEN_METEO).respond(json={"generationtime_ms": 0.2})  # no "results" key
    assert run(search("zzqx", settings=FALLBACK)) == []
