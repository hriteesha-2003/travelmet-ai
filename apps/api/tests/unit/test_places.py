"""T-113 check: the Overpass adapter with mocked HTTP (respx). Fixture answers are
normalised to `Place`, duplicates are merged, failures are a typed `Unavailable`, and
one batched, cached query is sent per destination (DATA-02, DATA-08, DATA-12).

Overpass answers here are hand-made in Overpass's JSON shape, not recorded data.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from app.core.config import Settings
from app.integrations.base import Throttle, Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.places import (
    OverpassPlaces,
    Place,
    PlacesResult,
    bounding_box,
    build_query,
    classify,
    merge_duplicates,
)

URL = "https://overpass.test/api/interpreter"
SETTINGS = Settings(
    app_env="test",
    overpass_url=URL,
    adapter_backoff_s=0,
    overpass_min_interval_s=0,
    contact_email="ops@travelmet.test",
    overpass_fallback_urls=[],  # one server's behaviour; the fallback is tested at the end
)
JAIPUR = (26.9124, 75.7873)


def node(id: int, lat: float, lon: float, **tags: str) -> dict[str, Any]:
    return {"type": "node", "id": id, "lat": lat, "lon": lon, "tags": tags}


def way(id: int, lat: float, lon: float, **tags: str) -> dict[str, Any]:
    return {"type": "way", "id": id, "center": {"lat": lat, "lon": lon}, "tags": tags}


def answer(*elements: dict[str, Any], remark: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "version": 0.6,
        "generator": "Overpass API (test)",
        "elements": list(elements),
    }
    if remark:
        body["remark"] = remark
    return body


# A small Jaipur-like answer: two attractions with duplicates, food, a stay, and junk.
FIXTURE = answer(
    way(
        1001,
        26.9239,
        75.8267,
        name="Hawa Mahal",
        historic="palace",
        tourism="attraction",
        wikidata="Q1092004",
        opening_hours="09:00-16:30",
        wheelchair="no",
    ),
    # The same palace mapped again as a point with a website: merged into the way.
    node(
        2001,
        26.9240,
        75.8268,
        name="Hawa Mahal",
        tourism="attraction",
        website="https://example.test/hawa",
    ),
    way(
        1002,
        26.9117,
        75.8195,
        **{
            "name": "Albert Hall Museum",
            "tourism": "museum",
            "fee": "yes",
            "name:en": "Albert Hall Museum",
            "name:hi": "अल्बर्ट हॉल",
        },
    ),
    # Same name close by (the building) and, through it, the same Wikidata item under
    # another name: all three are one museum.
    way(
        1003,
        26.9118,
        75.8196,
        name="Albert Hall Museum",
        building="yes",
        wikidata="Q4712386",
        tourism="museum",
    ),
    node(2002, 26.9119, 75.8197, name="Albert Hall", tourism="museum", wikidata="Q4712386"),
    node(
        3001,
        26.9200,
        75.8200,
        name="Laxmi Mishthan Bhandar",
        amenity="restaurant",
        cuisine="indian",
    ),
    # Same name and category but 2 km away: a different restaurant, kept.
    node(3002, 26.9380, 75.8200, name="Laxmi Mishthan Bhandar", amenity="restaurant"),
    # Same name as an attraction but a café: different category, kept.
    node(3003, 26.9239, 75.8267, name="Hawa Mahal", amenity="cafe"),
    node(4001, 26.9150, 75.8000, name="Hotel Pearl Palace", tourism="hotel", stars="3"),
    # Matched by two filters, so Overpass lists it twice: one entry.
    node(4001, 26.9150, 75.8000, name="Hotel Pearl Palace", tourism="hotel", stars="3"),
    # Skipped: no name, no coordinates, nothing we asked for, impossible coordinates.
    node(5001, 26.92, 75.82, tourism="museum"),
    {"type": "way", "id": 5002, "tags": {"name": "No geometry", "tourism": "museum"}},
    node(5003, 26.92, 75.82, name="Corner shop", shop="convenience"),
    node(5004, 95.0, 75.82, name="Off the map", tourism="museum"),
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def fetch(
    cache: Any = None, settings: Settings = SETTINGS, **kwargs: Any
) -> PlacesResult | Unavailable:
    async with make_http_client(settings) as client:
        adapter = OverpassPlaces(client=client, cache=cache or NoCache(), settings=settings)
        return await adapter.around(*JAIPUR, **kwargs)


def ok(result: PlacesResult | Unavailable) -> PlacesResult:
    assert isinstance(result, PlacesResult), result
    return result


def by_name(result: PlacesResult, name: str, category: str = "attraction") -> Place:
    [place] = [p for p in result.places if p.name == name and p.category == category]
    return place


class MemoryCache:
    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}
        self.ttls: list[timedelta] = []

    async def get(self, key: str) -> Any | None:
        return self.entries.get(key)

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.entries[key] = value
        self.ttls.append(ttl)


# --- Normalising fixtures ----------------------------------------------------------


@respx.mock
def test_fixture_is_normalised_to_places_by_category() -> None:
    respx.post(URL).respond(json=FIXTURE)
    result = ok(run(fetch()))

    assert result.counts == {"attraction": 2, "food": 3, "stay": 1}
    names = sorted((p.category, p.name) for p in result.places)
    assert names == [
        ("attraction", "Albert Hall Museum"),
        ("attraction", "Hawa Mahal"),
        ("food", "Hawa Mahal"),
        ("food", "Laxmi Mishthan Bhandar"),
        ("food", "Laxmi Mishthan Bhandar"),
        ("stay", "Hotel Pearl Palace"),
    ]
    hotel = by_name(result, "Hotel Pearl Palace", "stay")
    assert (hotel.kind, hotel.id, hotel.lat, hotel.lon) == ("hotel", "osm:node/4001", 26.915, 75.8)


@respx.mock
def test_ways_use_their_centre_and_keep_every_osm_tag() -> None:
    respx.post(URL).respond(json=FIXTURE)
    palace = by_name(ok(run(fetch())), "Hawa Mahal")

    assert palace.id == "osm:way/1001"
    assert (palace.lat, palace.lon) == (26.9239, 75.8267)
    assert palace.kind == "palace"  # historic=palace beats the generic tourism=attraction
    assert palace.tags["opening_hours"] == "09:00-16:30"
    assert palace.tags["wheelchair"] == "no"
    assert palace.tags["wikidata"] == "Q1092004"


@respx.mock
def test_english_name_is_preferred_and_local_names_are_kept_in_tags() -> None:
    respx.post(URL).respond(json=FIXTURE)
    museum = by_name(ok(run(fetch())), "Albert Hall Museum")
    assert museum.tags["name:hi"] == "अल्बर्ट हॉल"


@respx.mock
def test_every_place_carries_an_osm_source() -> None:
    respx.post(URL).respond(json=FIXTURE)
    result = ok(run(fetch()))
    for place in result.places:
        source = place.source
        assert source.type == "osm" and source.status == "verified"
        assert source.name == "OpenStreetMap"
        assert source.licence == "ODbL-1.0"
        assert source.attribution == "© OpenStreetMap contributors"
        assert source.retrieved_at is not None and source.retrieved_at.tzinfo is not None
    assert by_name(result, "Hawa Mahal").source.url == "https://www.openstreetmap.org/way/1001"


# --- Duplicates (the T-113 check) ----------------------------------------------------


@respx.mock
def test_duplicates_are_merged_into_the_richest_entry() -> None:
    respx.post(URL).respond(json=FIXTURE)
    result = ok(run(fetch()))

    palace = by_name(result, "Hawa Mahal")  # node 2001 is the same palace, 15 m away
    assert palace.also_ids == ["osm:node/2001"]
    assert palace.tags["website"] == "https://example.test/hawa"  # filled in from the node

    museum = by_name(result, "Albert Hall Museum")  # three objects, one Wikidata item
    assert museum.id == "osm:way/1002"  # most tags wins (5 against 4 and 3)
    assert museum.also_ids == ["osm:node/2002", "osm:way/1003"]
    assert museum.tags["wikidata"] == "Q4712386"
    assert museum.tags["fee"] == "yes"


@respx.mock
def test_same_name_far_apart_or_in_another_category_is_not_a_duplicate() -> None:
    respx.post(URL).respond(json=FIXTURE)
    result = ok(run(fetch()))
    assert len([p for p in result.places if p.name == "Laxmi Mishthan Bhandar"]) == 2
    assert by_name(result, "Hawa Mahal", "food").kind == "cafe"


@respx.mock
def test_an_object_listed_twice_appears_once() -> None:
    respx.post(URL).respond(json=FIXTURE)
    result = ok(run(fetch()))
    assert [p.id for p in result.places].count("osm:node/4001") == 1


def test_names_match_ignoring_case_accents_and_punctuation() -> None:
    def place(id: str, name: str, lat: float) -> Place:
        return Place.model_validate(
            {
                "id": id,
                "name": name,
                "category": "attraction",
                "kind": "fort",
                "lat": lat,
                "lon": 75.85,
                "tags": {"name": name},
                "source": {"type": "osm", "name": "OpenStreetMap", "status": "verified"},
            }
        )

    merged = merge_duplicates(
        [
            place("osm:node/1", "Amer Fort", 26.9855),
            place("osm:node/2", "AMER  fort!", 26.9856),
            place("osm:node/3", "Amér Fort", 26.9857),
        ]
    )
    assert len(merged) == 1 and len(merged[0].also_ids) == 2


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"tourism": "hotel", "amenity": "restaurant"}, ("stay", "hotel")),
        ({"amenity": "cafe"}, ("food", "cafe")),
        ({"tourism": "attraction", "historic": "fort"}, ("attraction", "fort")),
        ({"tourism": "museum", "historic": "palace"}, ("attraction", "museum")),
        ({"leisure": "garden"}, ("attraction", "garden")),
        ({"amenity": "place_of_worship", "wikidata": "Q1"}, ("attraction", "place_of_worship")),
        ({"shop": "mall"}, ("attraction", "mall")),
        ({"tourism": "attraction"}, ("attraction", "attraction")),
        ({"shop": "convenience"}, None),
    ],
)
def test_classify(tags: dict[str, str], expected: tuple[str, str] | None) -> None:
    assert classify(tags) == expected


# --- One polite, batched request -----------------------------------------------------


@respx.mock
def test_one_batched_post_per_destination_with_all_three_sets() -> None:
    route = respx.post(URL).respond(json=answer())
    run(fetch(radius_m=5000))

    assert route.call_count == 1
    request = route.calls.last.request
    assert request.headers["User-Agent"] == "TravelmetAI/0.1.0 (+ops@travelmet.test)"
    query = parse_qs(request.content.decode())["data"][0]
    assert query == build_query(26.9124, 75.7873, 5000)
    assert query.startswith("[out:json][timeout:25][bbox:")
    for out in (".attraction out", ".food out", ".stay out"):
        assert out in query


def test_bounding_box_reaches_the_radius_each_way() -> None:
    south, west, north, east = bounding_box(26.9124, 75.7873, 8000)
    assert round((north - south) * 111.32, 1) == 16.0  # km, north to south
    assert south < 26.9124 < north and west < 75.7873 < east
    assert bounding_box(89.99, 0, 25_000)[2] == 90  # clamped at the pole


@respx.mock
def test_radius_is_kept_within_limits() -> None:
    respx.post(URL).respond(json=answer())
    assert ok(run(fetch(radius_m=10))).radius_m == 500
    assert ok(run(fetch(radius_m=10**6))).radius_m == 25_000
    assert ok(run(fetch())).radius_m == SETTINGS.places_radius_m


@respx.mock
def test_requests_use_the_configured_timeout() -> None:
    route = respx.post(URL).respond(json=answer())
    run(fetch())
    assert route.calls.last.request.extensions["timeout"]["read"] == SETTINGS.overpass_timeout_s


# --- Failures are typed, never raised, never cached -----------------------------------


@respx.mock
def test_timeout_after_two_retries_is_places_unavailable() -> None:
    route = respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    result = run(fetch())
    assert isinstance(result, Unavailable)
    assert (result.provider, result.reason) == ("overpass", "places_unavailable")
    assert route.call_count == 3


@respx.mock
@pytest.mark.parametrize("status", [429, 502, 504])
def test_busy_server_is_retried_and_can_recover(status: int) -> None:
    route = respx.post(URL).mock(
        side_effect=[httpx.Response(status), httpx.Response(200, json=FIXTURE)]
    )
    assert ok(run(fetch())).counts["attraction"] == 2
    assert route.call_count == 2


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        # A broken instance answering 200 with an HTML error page.
        httpx.Response(200, text="<html>Error: runtime error: open64</html>"),
        httpx.Response(200, json={"elements": "not a list"}),
        httpx.Response(200, json={"version": 0.6}),
        # Overpass reports query timeouts as 200 plus a remark; the elements are partial.
        httpx.Response(
            200,
            json=answer(*FIXTURE["elements"], remark='runtime error: Query timed out in "query"'),
        ),
        httpx.Response(400, text="Error: line 1: parse error"),
    ],
)
def test_bad_answers_are_unavailable_not_exceptions_and_not_cached(
    response: httpx.Response,
) -> None:
    respx.post(URL).mock(return_value=response)
    cache = MemoryCache()
    result = run(fetch(cache))
    assert isinstance(result, Unavailable) and result.reason == "places_unavailable"
    assert cache.entries == {}


@respx.mock
def test_connection_errors_never_raise() -> None:
    respx.post(URL).mock(side_effect=httpx.ConnectError("no route"))
    assert isinstance(run(fetch()), Unavailable)


@respx.mock
def test_a_harmless_remark_does_not_fail_the_search() -> None:
    respx.post(URL).respond(json=answer(*FIXTURE["elements"], remark="Note: data from a mirror"))
    assert ok(run(fetch())).counts["stay"] == 1


# --- Caching -----------------------------------------------------------------------


@respx.mock
def test_repeat_lookups_are_served_from_the_cache() -> None:
    route = respx.post(URL).respond(json=FIXTURE)
    cache = MemoryCache()
    first = ok(run(fetch(cache)))

    # A few metres away rounds to the same entry, so the same destination never re-queries.
    async def again() -> PlacesResult | Unavailable:
        async with make_http_client(SETTINGS) as client:
            adapter = OverpassPlaces(client=client, cache=cache, settings=SETTINGS)
            return await adapter.around(26.91241, 75.78731)

    second = ok(run(again()))
    assert route.call_count == 1
    assert second == first
    assert cache.ttls == [timedelta(days=SETTINGS.places_cache_ttl_days)]


@respx.mock
def test_cache_serves_when_overpass_is_down() -> None:
    """E19: Overpass down, cache present → planning goes on from the cache."""
    respx.post(URL).mock(
        side_effect=[httpx.Response(200, json=FIXTURE), *[httpx.Response(504)] * 3]
    )
    cache = MemoryCache()
    ok(run(fetch(cache)))
    assert ok(run(fetch(cache))).counts == {"attraction": 2, "food": 3, "stay": 1}


@respx.mock
def test_a_corrupt_cache_entry_falls_back_to_overpass() -> None:
    route = respx.post(URL).respond(json=FIXTURE)
    cache = MemoryCache()
    ok(run(fetch(cache)))
    key = next(iter(cache.entries))
    cache.entries[key] = {"places": "garbage"}
    assert ok(run(fetch(cache))).counts["food"] == 3
    assert route.call_count == 2


@respx.mock
def test_different_radius_is_a_different_cache_entry() -> None:
    route = respx.post(URL).respond(json=answer())
    cache = MemoryCache()
    run(fetch(cache, radius_m=3000))
    run(fetch(cache, radius_m=8000))
    assert route.call_count == 2 and len(cache.entries) == 2


def test_throttle_is_shared_and_used() -> None:
    calls: list[str] = []

    class Recording(Throttle):
        async def wait(self) -> None:
            calls.append("wait")

    async def go() -> None:
        with respx.mock:
            respx.post(URL).respond(json=answer())
            async with make_http_client(SETTINGS) as client:
                adapter = OverpassPlaces(
                    client=client, cache=NoCache(), settings=SETTINGS, throttle=Recording(0)
                )
                await adapter.around(*JAIPUR)

    run(go())
    assert calls == ["wait"]


def test_retrieved_at_is_now() -> None:
    with respx.mock:
        respx.post(URL).respond(json=FIXTURE)
        before = datetime.now(UTC).replace(microsecond=0)
        result = ok(run(fetch()))
    assert before <= result.retrieved_at <= datetime.now(UTC)


# --- ADR 0076: a mirror when the first server fails ------------------------------------------

MIRROR = "https://overpass-mirror.test/api/interpreter"
WITH_MIRROR = Settings(**{**SETTINGS.model_dump(), "overpass_fallback_urls": [MIRROR]})


@respx.mock
def test_when_the_first_server_refuses_the_mirror_answers() -> None:
    first = respx.post(URL).respond(403)
    mirror = respx.post(MIRROR).respond(json=FIXTURE)
    result = ok(run(fetch(settings=WITH_MIRROR)))
    assert result.places and first.called and mirror.called


@respx.mock
def test_an_unfinished_answer_is_asked_of_the_mirror() -> None:
    respx.post(URL).respond(json=answer(remark="runtime error: Query timed out"))
    respx.post(MIRROR).respond(json=FIXTURE)
    assert ok(run(fetch(settings=WITH_MIRROR))).places


@respx.mock
def test_with_every_server_down_it_is_unavailable() -> None:
    respx.post(URL).respond(403)
    respx.post(MIRROR).respond(503)
    assert isinstance(run(fetch(settings=WITH_MIRROR)), Unavailable)
