"""Weather per trip day via Open-Meteo (DATA-05, D-12, T-115).

`OpenMeteoWeather.for_dates(lat, lon, tz, start, end)` returns one `DayWeather` per day:

- inside the forecast window (today + 15 days in the destination's time zone): the
  forecast, status `forecast`;
- beyond it, or when the forecast fails: the average of the same dates over the
  previous 10 years from the archive, status `historical`, labelled "Typical for these
  dates";
- if both fail: `value=None`, status `unavailable` with a reason. The job goes on (E22).

Weather is never generated (AC-09). Open-Meteo's free API is for non-commercial use,
under 10,000 calls a day, data CC BY 4.0 ("Weather data by Open-Meteo.com").
"""

import logging
import statistics
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.provenance import SourceRef
from app.integrations.base import Unavailable, get_json
from app.integrations.cache import Cache, MongoCache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "open_meteo"
UNAVAILABLE = "weather_unavailable"
FORECAST_DAYS = 16  # Open-Meteo's maximum: today plus 15 days
CLIMATE_YEARS = 10  # §8.3: average of the same dates over the previous 10 years
MIN_YEARS = 5  # fewer usable years than this and the day is unavailable
RAIN_DAY_MM = 1.0  # a day with at least this much counts as a rainy day
MAX_DAYS = 31  # trips are 1–7 days; this only guards against mistakes
NAME = "Open-Meteo"
LICENCE = "CC-BY-4.0"
ATTRIBUTION = "Weather data by Open-Meteo.com"
HOME = "https://open-meteo.com/"

# WMO weather codes as Open-Meteo documents them, in plain words.
WMO = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Thunderstorm with hail",
}


class Weather(BaseModel):
    t_max_c: float | None
    t_min_c: float | None
    # Forecast: Open-Meteo's chance of precipitation. Historical: the share of past
    # years with at least 1 mm on that date (the archive has no probabilities).
    rain_prob: int | None
    precipitation_mm: float | None
    code: int | None  # WMO code; for historical days, the most common one
    summary: str | None  # plain words for `code`


class DayWeather(BaseModel):
    date: date
    value: Weather | None  # None when unavailable
    source: SourceRef


class WeatherResult(BaseModel):
    days: list[DayWeather]


# --- Open-Meteo's answers, validated before use -------------------------------------------


class _Daily(BaseModel):
    model_config = ConfigDict(extra="ignore")

    time: list[date]
    temperature_2m_max: list[float | None]
    temperature_2m_min: list[float | None]
    precipitation_sum: list[float | None]
    weather_code: list[int | None]
    precipitation_probability_max: list[int | None] | None = None  # forecast only


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")

    daily: _Daily


def _rows(daily: _Daily) -> dict[date, dict[str, Any]]:
    n = len(daily.time)
    columns: dict[str, list[Any]] = {
        "t_max": daily.temperature_2m_max,
        "t_min": daily.temperature_2m_min,
        "rain_mm": daily.precipitation_sum,
        "code": daily.weather_code,
        "prob": daily.precipitation_probability_max or [None] * n,
    }
    if any(len(col) != n for col in columns.values()):
        raise ValueError("ragged daily arrays")
    return {d: {k: col[i] for k, col in columns.items()} for i, d in enumerate(daily.time)}


# --- Pure helpers -----------------------------------------------------------------------


def today_in(tz: str | None, now: datetime) -> date:
    try:
        return now.astimezone(ZoneInfo(tz)).date() if tz else now.astimezone(UTC).date()
    except ZoneInfoNotFoundError:
        return now.astimezone(UTC).date()


def same_day(year: int, day: date) -> date:
    """The same month and day in another year; 29 February becomes the 28th."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


def _round(x: float | None, digits: int = 1) -> float | None:
    return None if x is None else round(x, digits)


def _summary(code: int | None) -> str | None:
    return None if code is None else WMO.get(code)


def forecast_source(url: str, retrieved_at: datetime) -> SourceRef:
    return SourceRef(
        type="api_live",
        name=NAME,
        url=url,
        retrieved_at=retrieved_at,
        status="forecast",
        confidence="high",
        licence=LICENCE,
        attribution=ATTRIBUTION,
    )


def climate_source(url: str, retrieved_at: datetime, years: int) -> SourceRef:
    archive = SourceRef(
        type="api_live",
        name=f"{NAME} historical archive",
        url=url,
        retrieved_at=retrieved_at,
        status="historical",
        confidence="high",
        licence=LICENCE,
        attribution=ATTRIBUTION,
    )
    return SourceRef(
        type="derived",
        name=f"Typical for these dates ({years}-year average)",
        url=HOME,
        retrieved_at=retrieved_at,
        status="historical",
        confidence="medium",  # an average says what is usual, not what will happen
        licence=LICENCE,
        attribution=ATTRIBUTION,
        inputs=[archive],
    )


def unavailable(day: date, reason: str) -> DayWeather:
    return DayWeather(
        date=day,
        value=None,
        source=SourceRef(type="unavailable", name=NAME, status="unavailable", reason=reason),
    )


def climate_for(day: date, rows: dict[date, dict[str, Any]]) -> Weather | None:
    """Average of the same date over the previous CLIMATE_YEARS years, or None."""
    past = [rows.get(same_day(day.year - k, day)) for k in range(1, CLIMATE_YEARS + 1)]
    usable = [r for r in past if r and r["t_max"] is not None and r["t_min"] is not None]
    if len(usable) < MIN_YEARS:
        return None
    rain = [r["rain_mm"] for r in usable if r["rain_mm"] is not None]
    codes = [r["code"] for r in usable if r["code"] is not None]
    code = Counter(codes).most_common(1)[0][0] if codes else None
    return Weather(
        t_max_c=_round(statistics.fmean(r["t_max"] for r in usable)),
        t_min_c=_round(statistics.fmean(r["t_min"] for r in usable)),
        rain_prob=round(100 * sum(mm >= RAIN_DAY_MM for mm in rain) / len(rain)) if rain else None,
        precipitation_mm=_round(statistics.fmean(rain)) if rain else None,
        code=code,
        summary=_summary(code),
    )


# --- The adapter ------------------------------------------------------------------------


class OpenMeteoWeather:
    def __init__(self, *, client: httpx.AsyncClient, cache: Cache, settings: Settings) -> None:
        self._client = client
        self._cache = cache
        self._settings = settings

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
        if end < start or (end - start).days >= MAX_DAYS:
            raise ValueError("Dates must run forward and cover at most 31 days.")
        lat, lon = round(lat, 3), round(lon, 3)  # ~100 m: plenty for weather, better caching
        today = today_in(tz, now or datetime.now(UTC))
        last_forecast_day = today + timedelta(days=FORECAST_DAYS - 1)
        days = [start + timedelta(days=i) for i in range((end - start).days + 1)]

        result: dict[date, DayWeather] = {}
        in_window = [d for d in days if today <= d <= last_forecast_day]
        if in_window:
            result.update(await self._forecast(lat, lon, tz, in_window[0], in_window[-1]))
        rest = [d for d in days if d not in result]
        if rest:
            climate = await self._climate(lat, lon, tz, rest)
            for d in rest:
                result[d] = climate.get(d) or unavailable(d, UNAVAILABLE)
        return WeatherResult(days=[result[d] for d in days])

    async def _forecast(
        self, lat: float, lon: float, tz: str | None, start: date, end: date
    ) -> dict[date, DayWeather]:
        url = self._settings.open_meteo_forecast_url
        params = {
            "latitude": str(lat),
            "longitude": str(lon),
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,"
            "precipitation_probability_max,weather_code",
            "timezone": tz or "auto",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        ttl = timedelta(hours=self._settings.forecast_cache_ttl_hours)
        fetched = await self._daily(url, params, ttl)
        if fetched is None:
            return {}  # the caller tries the 10-year average for these days
        rows, retrieved_at = fetched
        out: dict[date, DayWeather] = {}
        for day, r in rows.items():
            if not start <= day <= end or r["t_max"] is None or r["t_min"] is None:
                continue  # a day the model has no data for: let the average cover it
            out[day] = DayWeather(
                date=day,
                value=Weather(
                    t_max_c=_round(r["t_max"]),
                    t_min_c=_round(r["t_min"]),
                    rain_prob=r["prob"],
                    precipitation_mm=_round(r["rain_mm"]),
                    code=r["code"],
                    summary=_summary(r["code"]),
                ),
                source=forecast_source(url, retrieved_at),
            )
        return out

    async def _climate(
        self, lat: float, lon: float, tz: str | None, days: list[date]
    ) -> dict[date, DayWeather]:
        """One archive request covering the same dates in each of the previous 10 years."""
        first, last = days[0], days[-1]
        url = self._settings.open_meteo_archive_url
        params = {
            "latitude": str(lat),
            "longitude": str(lon),
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
            "timezone": tz or "auto",
            "start_date": same_day(first.year - CLIMATE_YEARS, first).isoformat(),
            "end_date": same_day(last.year - 1, last).isoformat(),
        }
        ttl = timedelta(days=self._settings.climate_cache_ttl_days)
        fetched = await self._daily(url, params, ttl)
        if fetched is None:
            return {}
        rows, retrieved_at = fetched
        source = climate_source(url, retrieved_at, CLIMATE_YEARS)
        out: dict[date, DayWeather] = {}
        for day in days:
            weather = climate_for(day, rows)
            if weather is not None:
                out[day] = DayWeather(date=day, value=weather, source=source)
        return out

    async def _daily(
        self, url: str, params: dict[str, str], ttl: timedelta
    ) -> tuple[dict[date, dict[str, Any]], datetime] | None:
        """Rows by date and when Open-Meteo sent them (kept with the cache entry, so a
        cached forecast shows its real age)."""
        key = cache_key(PROVIDER, {"url": url, **params})
        cached = await self._cache.get(key)
        if cached is not None:
            try:
                rows = _rows(_Response.model_validate(cached["answer"]).daily)
                return rows, datetime.fromisoformat(cached["retrieved_at"])
            except (ValidationError, ValueError, KeyError, TypeError):
                logger.warning("weather_cache_entry_invalid")  # fall through to Open-Meteo

        raw = await get_json(
            self._client,
            url,
            provider=PROVIDER,
            params=list(params.items()),
            timeout_s=self._settings.open_meteo_timeout_s,
            retries=self._settings.adapter_retries,
            backoff_s=self._settings.adapter_backoff_s,
        )
        if isinstance(raw, Unavailable):
            logger.warning("weather_unavailable", extra={"reason": raw.reason})
            return None
        try:
            rows = _rows(_Response.model_validate(raw).daily)
        except (ValidationError, ValueError):
            logger.warning("weather_bad_response")
            return None
        retrieved_at = _now()
        await self._cache.set(
            key,
            provider=PROVIDER,
            value={"answer": raw, "retrieved_at": retrieved_at.isoformat()},
            ttl=ttl,
        )
        return rows, retrieved_at


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


# --- FastAPI dependency (the planner's weather node uses the class directly) -------------


def get_weather(request: Request, db: DbDep, settings: SettingsDep) -> OpenMeteoWeather:
    return OpenMeteoWeather(client=request.app.state.http, cache=MongoCache(db), settings=settings)


WeatherDep = Annotated[OpenMeteoWeather, Depends(get_weather)]
