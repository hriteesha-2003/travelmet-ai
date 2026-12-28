"""Places around a destination via Overpass (DATA-02, DATA-08, DATA-12, T-113).

`OverpassPlaces.around(lat, lon)` sends ONE batched query for attractions, food and
stays, normalises every element to `Place` (OSM tags kept), merges duplicates and
caches the result per destination. It never raises: failures come back as a typed
`Unavailable` with reason `places_unavailable` (the planner's error code, §9.2).

Overpass's public instance is a community service (about 10,000 requests and 1 GB a
day per user; apps that only read OSM data are discouraged there). Hence one cached
query per destination, a throttle, and a configurable URL (settings.overpass_url).
"""

import logging
import math
import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.provenance import SourceRef
from app.integrations.base import Throttle, Unavailable, request_json
from app.integrations.cache import Cache, MongoCache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "overpass"
UNAVAILABLE = "places_unavailable"
# Bump when the query or the normalisation changes, so old cache entries are not reused.
QUERY_VERSION = 1
SERVER_TIMEOUT_S = 25  # asked of Overpass; the HTTP timeout (30 s) is a little longer
MIN_RADIUS_M = 500
MAX_RADIUS_M = 25_000
# Safety caps per set, so one dense city cannot produce a huge answer.
OUT_LIMIT = {"attraction": 2000, "food": 2000, "stay": 1000}
# Two mappings of the same thing (a node inside a building's outline) sit this close.
SAME_PLACE_M = 150
OSM_NAME = "OpenStreetMap"
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
OSM_LICENCE = "ODbL-1.0"

Category = Literal["attraction", "food", "stay"]

# --- What we ask for ----------------------------------------------------------------
# Attractions cover the interests in options.py: history, culture, art, nature,
# shopping, photography (viewpoints). Memorials and places of worship are numerous,
# so only notable ones (with a Wikidata item) are included.
TOURISM_SIGHTS = ("attraction", "museum", "gallery", "viewpoint", "zoo", "aquarium", "theme_park")
HISTORIC = (
    "monument",
    "castle",
    "fort",
    "palace",
    "ruins",
    "archaeological_site",
    "city_gate",
    "tomb",
)
LEISURE = ("park", "garden", "nature_reserve")
FOOD = ("restaurant", "cafe", "fast_food", "food_court")
STAY = ("hotel", "guest_house", "hostel", "motel", "apartment")


def _any(values: Iterable[str]) -> str:
    return "^(" + "|".join(values) + ")$"


def bounding_box(lat: float, lon: float, radius_m: int) -> tuple[float, float, float, float]:
    """South, west, north, east of a square reaching radius_m from the centre each way."""
    dlat = radius_m / 111_320
    dlon = radius_m / (111_320 * max(math.cos(math.radians(lat)), 0.01))
    return (
        round(max(lat - dlat, -90), 5),
        round(max(lon - dlon, -180), 5),
        round(min(lat + dlat, 90), 5),
        round(min(lon + dlon, 180), 5),
    )


def build_query(lat: float, lon: float, radius_m: int) -> str:
    """One Overpass QL request with three output sets: attractions, food, stays.

    A global bounding box is much cheaper for the server than `around:` with these
    tag filters (the around form timed out on the public instance; the box took 15 s).
    """
    box = ",".join(str(v) for v in bounding_box(lat, lon, radius_m))
    attractions = [
        f'nwr["tourism"~"{_any(TOURISM_SIGHTS)}"]["name"];',
        f'nwr["historic"~"{_any(HISTORIC)}"]["name"];',
        'nwr["historic"="memorial"]["name"]["wikidata"];',
        f'nwr["leisure"~"{_any(LEISURE)}"]["name"];',
        'nwr["amenity"="place_of_worship"]["name"]["wikidata"];',
        'nwr["amenity"="marketplace"]["name"];',
        'nwr["shop"="mall"]["name"];',
    ]
    return "\n".join(
        [
            f"[out:json][timeout:{SERVER_TIMEOUT_S}][bbox:{box}];",
            "(",
            *attractions,
            ")->.attraction;",
            f".attraction out tags center qt {OUT_LIMIT['attraction']};",
            f'nwr["amenity"~"{_any(FOOD)}"]["name"]->.food;',
            f".food out tags center qt {OUT_LIMIT['food']};",
            f'nwr["tourism"~"{_any(STAY)}"]["name"]->.stay;',
            f".stay out tags center qt {OUT_LIMIT['stay']};",
        ]
    )


# --- Overpass's answer, validated before use ------------------------------------------


class _Point(BaseModel):
    lat: float
    lon: float


class _Element(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Literal["node", "way", "relation"]
    id: int
    lat: float | None = None  # nodes
    lon: float | None = None
    center: _Point | None = None  # ways and relations ("out center")
    tags: dict[str, str] = {}


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")

    elements: list[_Element]
    # Overpass reports some failures (timeouts, memory) as HTTP 200 with a remark.
    remark: str | None = None


# --- What callers get -----------------------------------------------------------------


class Place(BaseModel):
    """One attraction, food place or stay, as OpenStreetMap describes it."""

    id: str  # "osm:way/123", the place_id used in itineraries (§9.2)
    name: str  # English name when OSM has one, otherwise the local name
    category: Category
    kind: str  # e.g. museum, fort, restaurant, hotel
    lat: float
    lon: float
    tags: dict[str, str]  # every OSM tag (DATA-02): opening_hours, fee, wikidata, cuisine…
    also_ids: list[str] = []  # other OSM objects merged into this one as duplicates
    source: SourceRef


class PlacesResult(BaseModel):
    lat: float
    lon: float
    radius_m: int
    places: list[Place]
    counts: dict[Category, int]  # after merging; the coverage tier reads these (§8.5)
    retrieved_at: datetime


def osm_url(element_id: str) -> str:
    kind, number = element_id.removeprefix("osm:").split("/")
    return f"https://www.openstreetmap.org/{kind}/{number}"


def _osm_source(element_id: str, retrieved_at: datetime) -> SourceRef:
    return SourceRef(
        type="osm",
        name=OSM_NAME,
        url=osm_url(element_id),
        retrieved_at=retrieved_at,
        status="verified",
        confidence="high",
        licence=OSM_LICENCE,
        attribution=OSM_ATTRIBUTION,
    )


def classify(tags: dict[str, str]) -> tuple[Category, str] | None:
    """Category and kind from the tags; None for anything we did not ask for."""
    tourism, amenity = tags.get("tourism"), tags.get("amenity")
    if tourism in STAY:
        return "stay", tourism
    if amenity in FOOD:
        return "food", amenity
    historic, leisure = tags.get("historic"), tags.get("leisure")
    # The most specific tag wins: tourism=attraction + historic=fort is a fort.
    if tourism in TOURISM_SIGHTS and tourism != "attraction":
        return "attraction", tourism
    if historic in HISTORIC or historic == "memorial":
        return "attraction", historic
    if leisure in LEISURE:
        return "attraction", leisure
    if amenity in ("place_of_worship", "marketplace"):
        return "attraction", amenity
    if tags.get("shop") == "mall":
        return "attraction", "mall"
    if tourism == "attraction":
        return "attraction", "attraction"
    return None


def distance_m(a: Place, b: Place) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat, dlon = lat2 - lat1, math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _name_key(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name).casefold()
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))  # "é" → "e"
    return re.sub(r"[^\w]+", " ", plain).strip()


def _richness(place: Place) -> tuple[int, int]:
    # More tags is a better description; ways and relations outline the real place.
    return len(place.tags), 0 if place.id.startswith("osm:node/") else 1


def merge_duplicates(places: list[Place]) -> list[Place]:
    """One entry per real place (T-113 check). Duplicates are the same Wikidata item,
    or the same name and category within SAME_PLACE_M. The richest entry is kept,
    gains the other entries' missing tags, and lists their ids in `also_ids`."""
    parent = list(range(len(places)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        parent[find(i)] = find(j)

    by_wikidata: dict[str, int] = {}
    by_name: dict[tuple[str, str], list[int]] = {}
    for i, place in enumerate(places):
        qid = place.tags.get("wikidata")
        if qid:
            if qid in by_wikidata:
                union(i, by_wikidata[qid])
            else:
                by_wikidata[qid] = i
        key = (place.category, _name_key(place.name))
        for j in by_name.setdefault(key, []):
            if distance_m(place, places[j]) <= SAME_PLACE_M:
                union(i, j)
        by_name[key].append(i)

    groups: dict[int, list[Place]] = {}
    for i, place in enumerate(places):
        groups.setdefault(find(i), []).append(place)

    merged: list[Place] = []
    for group in groups.values():
        if len(group) == 1:
            merged.append(group[0])
            continue
        keep = max(group, key=_richness)
        others = [p for p in group if p is not keep]
        tags = dict(keep.tags)
        for other in others:
            for k, v in other.tags.items():
                tags.setdefault(k, v)
        also = sorted({*keep.also_ids, *(p.id for p in others)} - {keep.id})
        merged.append(keep.model_copy(update={"tags": tags, "also_ids": also}))
    return merged


def normalise(elements: list[_Element], retrieved_at: datetime) -> list[Place]:
    places: list[Place] = []
    seen: set[str] = set()
    for el in elements:
        element_id = f"osm:{el.type}/{el.id}"
        if element_id in seen:
            continue  # the same object matched two filters
        point = (
            _Point(lat=el.lat, lon=el.lon)
            if el.lat is not None and el.lon is not None
            else el.center
        )
        name = el.tags.get("name:en") or el.tags.get("name")
        found = classify(el.tags)
        if point is None or not name or not found:
            continue
        if not (-90 <= point.lat <= 90 and -180 <= point.lon <= 180):
            continue
        seen.add(element_id)
        category, kind = found
        places.append(
            Place(
                id=element_id,
                name=name.strip(),
                category=category,
                kind=kind,
                lat=point.lat,
                lon=point.lon,
                tags=el.tags,
                source=_osm_source(element_id, retrieved_at),
            )
        )
    return merge_duplicates(places)


def _counts(places: list[Place]) -> dict[Category, int]:
    counts: dict[Category, int] = {"attraction": 0, "food": 0, "stay": 0}
    for place in places:
        counts[place.category] += 1
    return counts


class OverpassPlaces:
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
        self._throttle = throttle or Throttle(settings.overpass_min_interval_s)

    def _request(
        self, lat: float, lon: float, radius_m: int | None
    ) -> tuple[float, float, int, str]:
        radius = max(MIN_RADIUS_M, min(radius_m or self._settings.places_radius_m, MAX_RADIUS_M))
        # ~11 m of rounding, so the same destination always hits the same cache entry.
        lat, lon = round(lat, 4), round(lon, 4)
        key = cache_key(PROVIDER, {"lat": lat, "lon": lon, "radius_m": radius, "v": QUERY_VERSION})
        return lat, lon, radius, key

    async def _from_cache(self, key: str) -> PlacesResult | None:
        cached = await self._cache.get(key)
        if cached is None:
            return None
        try:
            return PlacesResult.model_validate(cached)
        except ValidationError:
            logger.warning("places_cache_entry_invalid")
            return None

    async def cached(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | None:
        """What is already cached, without asking Overpass (for fast paths like saving a trip)."""
        *_, key = self._request(lat, lon, radius_m)
        return await self._from_cache(key)

    async def _ask(self, query: str) -> "_Response | Unavailable":
        """The first complete answer from OVERPASS_URL, then each fallback in turn (ADR 0076)."""
        failure = Unavailable(PROVIDER, UNAVAILABLE, "Overpass did not answer.")
        for url in [self._settings.overpass_url, *self._settings.overpass_fallback_urls]:
            raw = await request_json(
                self._client,
                "POST",
                url,
                provider=PROVIDER,
                form={"data": query},
                timeout_s=self._settings.overpass_timeout_s,
                retries=self._settings.adapter_retries,
                backoff_s=self._settings.adapter_backoff_s,
                throttle=self._throttle,
            )
            if isinstance(raw, Unavailable):
                logger.warning("places_unavailable", extra={"reason": raw.reason, "server": url})
                failure = Unavailable(PROVIDER, UNAVAILABLE, raw.message)
                continue
            try:
                response = _Response.model_validate(raw)
            except ValidationError:
                logger.warning("places_bad_response", extra={"server": url})
                failure = Unavailable(PROVIDER, UNAVAILABLE, "Overpass sent an unexpected answer.")
                continue
            if response.remark and "error" in response.remark.casefold():
                # e.g. "runtime error: Query timed out": the elements are incomplete.
                logger.warning(
                    "places_runtime_error", extra={"remark": response.remark[:200], "server": url}
                )
                failure = Unavailable(
                    PROVIDER, UNAVAILABLE, "Overpass could not finish the search."
                )
                continue
            return response
        return failure

    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable:
        lat, lon, radius, key = self._request(lat, lon, radius_m)
        hit = await self._from_cache(key)
        if hit is not None:
            return hit

        found = await self._ask(build_query(lat, lon, radius))
        if isinstance(found, Unavailable):
            return found
        response = found

        retrieved_at = datetime.now(UTC).replace(microsecond=0)
        places = normalise(response.elements, retrieved_at)
        result = PlacesResult(
            lat=lat,
            lon=lon,
            radius_m=radius,
            places=places,
            counts=_counts(places),
            retrieved_at=retrieved_at,
        )
        await self._cache.set(
            key,
            provider=PROVIDER,
            value=result.model_dump(mode="json"),
            ttl=timedelta(days=self._settings.places_cache_ttl_days),
        )
        return result


# --- FastAPI dependency (the planner and the coverage audit use the class directly) --


def get_places(request: Request, db: DbDep, settings: SettingsDep) -> OverpassPlaces:
    return OverpassPlaces(
        client=request.app.state.http,
        cache=MongoCache(db),
        settings=settings,
        throttle=request.app.state.overpass_throttle,
    )


PlacesDep = Annotated[OverpassPlaces, Depends(get_places)]
