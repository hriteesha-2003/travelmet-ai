"""Place search and autocomplete via Photon (DATA-01, DATA-08, DATA-12, T-107).

`PhotonGeocoder.search("jaip")` returns destinations with name, coordinates,
country and time zone, each result carrying its `SourceRef`, or a typed
`Unavailable` (reason `geocoding_unavailable` for the UI, §17) if Photon fails
and nothing is cached. It never raises.

Photon's public instance allows "very occasional searches" (A-01), so: 30-day
cache, one request a second per process, identifying User-Agent, and the web
app debounces typing (T-108).

When Photon fails (it refuses some hosts' shared addresses: Render's free plan, ADR
0074), the search asks Open-Meteo's geocoding API instead, which returns cities and
towns from GeoNames with their time zone. After a failure Photon is skipped for
PHOTON_COOLDOWN, so a search doesn't wait out Photon's timeout and retries each time.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.provenance import SourceRef
from app.integrations import timezones
from app.integrations.base import Throttle, Unavailable, get_json
from app.integrations.cache import Cache, MongoCache, cache_key
from app.integrations.timezones import TimeZoneLookup

logger = logging.getLogger(__name__)

PROVIDER = "photon"
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 100
MAX_RESULTS = 10
# Places a trip can go to. Streets, houses and whole countries are left out.
LAYERS = ("city", "locality", "district", "county", "state")
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
OSM_LICENCE = "ODbL-1.0"

FALLBACK_PROVIDER = "open_meteo_geocoding"
OPEN_METEO_GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
GEONAMES_ATTRIBUTION = "Open-Meteo geocoding · GeoNames, CC BY 4.0"
PHOTON_COOLDOWN = timedelta(minutes=10)
FALLBACK_TIMEOUT_S = 6.0
# When Photon last failed, per base URL: until then, searches go straight to the fallback.
_photon_down_until: dict[str, datetime] = {}

# --- Photon's response (GeoJSON), validated before use ----------------------------------


class _PhotonGeometry(BaseModel):
    type: Literal["Point"]
    coordinates: tuple[float, float]  # [lon, lat], GeoJSON order


class _PhotonProperties(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    country: str | None = None
    countrycode: str | None = None
    state: str | None = None
    county: str | None = None
    city: str | None = None
    type: str | None = None
    osm_type: str | None = None
    osm_id: int | None = None


class _PhotonFeature(BaseModel):
    geometry: _PhotonGeometry
    properties: _PhotonProperties


class _PhotonResponse(BaseModel):
    features: list[_PhotonFeature]


# --- What callers get --------------------------------------------------------------------


class TimeZone(BaseModel):
    value: str | None  # IANA name, e.g. "Asia/Kolkata"; None when unknown
    source: SourceRef


class Place(BaseModel):
    """One geocoding result. `source` covers the Photon fields; the time zone has its own."""

    name: str
    region: str | None = Field(description="State or county, for telling places apart")
    country: str | None
    country_code: str | None  # ISO 3166-1 alpha-2, upper case
    lat: float
    lon: float
    kind: str | None  # Photon's type, e.g. city, state
    osm_id: str | None  # e.g. "R1950063" (relation), for de-duplication and links
    time_zone: TimeZone
    source: SourceRef


def _osm_ref(props: _PhotonProperties) -> tuple[str | None, str | None]:
    if props.osm_type and props.osm_id is not None:
        kinds = {"N": "node", "W": "way", "R": "relation"}
        kind = kinds.get(props.osm_type.upper())
        url = f"https://www.openstreetmap.org/{kind}/{props.osm_id}" if kind else None
        return f"{props.osm_type.upper()}{props.osm_id}", url
    return None, None


def _photon_source(url: str | None, retrieved_at: datetime) -> SourceRef:
    return SourceRef(
        type="api_live",
        name="Photon (OpenStreetMap data)",
        url=url,
        retrieved_at=retrieved_at,
        status="verified",
        confidence="high",
        licence=OSM_LICENCE,
        attribution=OSM_ATTRIBUTION,
    )


def _time_zone(value: str | None, place_source: SourceRef) -> TimeZone:
    if value is None:
        source = SourceRef(
            type="unavailable",
            name=timezones.DATA_NAME,
            status="unavailable",
            reason="no_time_zone",
        )
    else:
        source = SourceRef(
            type="derived",
            name=timezones.DATA_NAME,
            url=timezones.DATA_URL,
            status="verified",
            confidence="high",
            licence=timezones.DATA_LICENCE,
            attribution="timezone-boundary-builder, © OpenStreetMap contributors",
            inputs=[place_source],  # computed from Photon's coordinates
        )
    return TimeZone(value=value, source=source)


class PhotonGeocoder:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        cache: Cache,
        time_zones: TimeZoneLookup,
        settings: Settings,
        throttle: Throttle | None = None,
    ) -> None:
        self._client = client
        self._cache = cache
        self._time_zones = time_zones
        self._settings = settings
        self._throttle = throttle or Throttle(settings.photon_min_interval_s)

    async def search(
        self, query: str, *, limit: int = 5, lang: str = "en"
    ) -> list[Place] | Unavailable:
        q = " ".join(query.split())[:MAX_QUERY_LENGTH]
        if len(q) < MIN_QUERY_LENGTH:
            return []
        limit = max(1, min(limit, MAX_RESULTS))
        request = {"q": q.casefold(), "limit": limit, "lang": lang, "layers": list(LAYERS)}
        key = cache_key(PROVIDER, request)

        cached = await self._cache.get(key)
        if cached is not None:
            try:
                return [Place.model_validate(item) for item in cached]
            except ValidationError:
                logger.warning("geocoding_cache_entry_invalid")  # fall through to Photon

        base = self._settings.photon_base_url.rstrip("/")
        now = datetime.now(UTC)
        if _photon_down_until.get(base, now) > now and self._settings.geocoding_fallback:
            return await self._fallback(q, limit, lang, key)

        params: list[tuple[str, str]] = [("q", q), ("limit", str(limit)), ("lang", lang)]
        params += [("layer", layer) for layer in LAYERS]
        raw = await get_json(
            self._client,
            f"{self._settings.photon_base_url.rstrip('/')}/api/",
            provider=PROVIDER,
            params=params,
            timeout_s=self._settings.photon_timeout_s,
            retries=self._settings.adapter_retries,
            backoff_s=self._settings.adapter_backoff_s,
            throttle=self._throttle,
        )
        if isinstance(raw, Unavailable):
            logger.warning("geocoding_unavailable", extra={"reason": raw.reason})
            if self._settings.geocoding_fallback:
                _photon_down_until[base] = datetime.now(UTC) + PHOTON_COOLDOWN
                return await self._fallback(q, limit, lang, key)
            return Unavailable(PROVIDER, "geocoding_unavailable", raw.message)

        places = await self._parse(raw)
        if isinstance(places, Unavailable):
            return places
        await self._cache.set(
            key,
            provider=PROVIDER,
            value=[p.model_dump(mode="json") for p in places],
            ttl=timedelta(days=self._settings.geocoding_cache_ttl_days),
        )
        return places

    async def _fallback(self, q: str, limit: int, lang: str, key: str) -> list[Place] | Unavailable:
        """Cities and towns from Open-Meteo's geocoding API (GeoNames data)."""
        raw = await get_json(
            self._client,
            OPEN_METEO_GEOCODING,
            provider=FALLBACK_PROVIDER,
            params=[("name", q), ("count", str(limit)), ("language", lang), ("format", "json")],
            timeout_s=FALLBACK_TIMEOUT_S,
            retries=1,
            backoff_s=self._settings.adapter_backoff_s,
        )
        if isinstance(raw, Unavailable):
            logger.warning("geocoding_fallback_unavailable", extra={"reason": raw.reason})
            return Unavailable(FALLBACK_PROVIDER, "geocoding_unavailable", raw.message)
        results = raw.get("results") if isinstance(raw, dict) else None
        retrieved_at = datetime.now(UTC).replace(microsecond=0)
        source = SourceRef(
            type="api_live",
            name="Open-Meteo geocoding (GeoNames data)",
            url="https://open-meteo.com/en/docs/geocoding-api",
            retrieved_at=retrieved_at,
            status="verified",
            confidence="high",
            licence="CC-BY-4.0",
            attribution=GEONAMES_ATTRIBUTION,
        )
        places: list[Place] = []
        for item in results if isinstance(results, list) else []:
            if not isinstance(item, dict):
                continue
            name, lat, lon = item.get("name"), item.get("latitude"), item.get("longitude")
            if not isinstance(name, str) or not name:
                continue
            if not isinstance(lat, int | float) or not isinstance(lon, int | float):
                continue
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            code = item.get("country_code")
            zone = item.get("timezone")
            if not isinstance(zone, str):
                zone = await self._time_zones.at(lat=float(lat), lon=float(lon))
            places.append(
                Place(
                    name=name,
                    region=item.get("admin1") if isinstance(item.get("admin1"), str) else None,
                    country=item.get("country") if isinstance(item.get("country"), str) else None,
                    country_code=code.upper() if isinstance(code, str) else None,
                    lat=float(lat),
                    lon=float(lon),
                    kind="city",
                    osm_id=None,
                    time_zone=TimeZone(
                        value=zone,
                        source=source if zone else _time_zone(None, source).source,
                    ),
                    source=source,
                )
            )
        await self._cache.set(
            key,
            provider=FALLBACK_PROVIDER,
            value=[p.model_dump(mode="json") for p in places],
            ttl=timedelta(days=self._settings.geocoding_cache_ttl_days),
        )
        return places

    async def _parse(self, raw: Any) -> list[Place] | Unavailable:
        try:
            response = _PhotonResponse.model_validate(raw)
        except ValidationError:
            logger.warning("geocoding_bad_response")
            return Unavailable(
                PROVIDER, "geocoding_unavailable", "Photon sent an unexpected answer."
            )

        retrieved_at = datetime.now(UTC).replace(microsecond=0)
        places: list[Place] = []
        seen: set[str] = set()
        for feature in response.features:
            props = feature.properties
            if not props.name:
                continue  # nothing to show the user
            lon, lat = feature.geometry.coordinates
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            osm_id, osm_url = _osm_ref(props)
            if osm_id and osm_id in seen:
                continue
            if osm_id:
                seen.add(osm_id)
            source = _photon_source(osm_url, retrieved_at)
            zone = await self._time_zones.at(lat=lat, lon=lon)
            places.append(
                Place(
                    name=props.name,
                    region=props.state or props.county,
                    country=props.country,
                    country_code=props.countrycode.upper() if props.countrycode else None,
                    lat=lat,
                    lon=lon,
                    kind=props.type,
                    osm_id=osm_id,
                    time_zone=_time_zone(zone, source),
                    source=source,
                )
            )
        return places


# --- FastAPI dependency (used by GET /destinations/search, T-108) ------------------------


def get_geocoder(request: Request, db: DbDep, settings: SettingsDep) -> PhotonGeocoder:
    return PhotonGeocoder(
        client=request.app.state.http,
        cache=MongoCache(db),
        time_zones=timezones.OfflineTimeZones(),
        settings=settings,
        throttle=request.app.state.photon_throttle,
    )


GeocoderDep = Annotated[PhotonGeocoder, Depends(get_geocoder)]
