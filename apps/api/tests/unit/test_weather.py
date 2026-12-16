"""T-115 check: the Open-Meteo adapter with mocked HTTP (respx). Dates beyond the
forecast window return `historical`; failure returns `unavailable` (DATA-05, AC-09).

Open-Meteo answers here are hand-made in Open-Meteo's JSON shape, not recorded data.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.integrations.base import make_http_client
from app.integrations.cache import NoCache
from app.integrations.weather import (
    ATTRIBUTION,
    OpenMeteoWeather,
    WeatherResult,
    same_day,
    today_in,
)

FORECAST = "https://forecast.test/v1/forecast"
ARCHIVE = "https://archive.test/v1/archive"
SETTINGS = Settings(
    app_env="test",
    open_meteo_forecast_url=FORECAST,
    open_meteo_archive_url=ARCHIVE,
    adapter_backoff_s=0,
    contact_email="ops@travelmet.test",
)
JAIPUR = (26.9124, 75.7873)
TZ = "Asia/Kolkata"
# 20:00 UTC on 16 Dec is already 17 Dec in Kolkata, so the window is 17 Dec – 1 Jan.
NOW = datetime(2026, 12, 16, 20, 0, tzinfo=UTC)


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def forecast_answer(start: date, end: date) -> dict[str, Any]:
    span = days(start, end)
    return {
        "latitude": 26.9,
        "longitude": 75.8,
        "timezone": TZ,
        "daily": {
            "time": [d.isoformat() for d in span],
            "temperature_2m_max": [24.0 + i for i in range(len(span))],
            "temperature_2m_min": [9.0 + i for i in range(len(span))],
            "precipitation_sum": [0.0] * len(span),
            "precipitation_probability_max": [10 * (i % 10) for i in range(len(span))],
            "weather_code": [0] * len(span),
        },
    }


def archive_answer(
    start: date,
    end: date,
    *,
    rainy_years: frozenset[int] | set[int] = frozenset(),
    skip: frozenset[int] | set[int] = frozenset(),
) -> dict[str, Any]:  # noqa: E501
    """Each year's temperature is 20 + (year - 2016), so 10-year averages are exact."""
    span = [d for d in days(start, end) if d.year not in skip]
    return {
        "daily": {
            "time": [d.isoformat() for d in span],
            "temperature_2m_max": [20.0 + (d.year - 2016) for d in span],
            "temperature_2m_min": [5.0 + (d.year - 2016) for d in span],
            "precipitation_sum": [4.0 if d.year in rainy_years else 0.2 for d in span],
            "weather_code": [61 if d.year in rainy_years else 1 for d in span],
        }
    }


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def weather(start: date, end: date, cache: Any = None, tz: str | None = TZ) -> WeatherResult:
    async with make_http_client(SETTINGS) as client:
        adapter = OpenMeteoWeather(client=client, cache=cache or NoCache(), settings=SETTINGS)
        return await adapter.for_dates(*JAIPUR, tz=tz, start=start, end=end, now=NOW)


def archive_route(**kwargs: Any) -> respx.Route:
    def reply(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        return httpx.Response(
            200,
            json=archive_answer(
                date.fromisoformat(q["start_date"]), date.fromisoformat(q["end_date"]), **kwargs
            ),
        )

    return respx.get(ARCHIVE).mock(side_effect=reply)


def forecast_route() -> respx.Route:
    def reply(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        return httpx.Response(
            200,
            json=forecast_answer(
                date.fromisoformat(q["start_date"]), date.fromisoformat(q["end_date"])
            ),
        )

    return respx.get(FORECAST).mock(side_effect=reply)


class MemoryCache:
    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}
        self.ttls: list[timedelta] = []

    async def get(self, key: str) -> Any | None:
        return self.entries.get(key)

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.entries[key] = value
        self.ttls.append(ttl)


# --- The T-115 check -----------------------------------------------------------------------


@respx.mock
def test_dates_beyond_the_forecast_window_are_historical() -> None:
    f = forecast_route()
    archive_route(rainy_years={2017, 2020, 2023})
    result = run(weather(date(2027, 3, 10), date(2027, 3, 12)))

    assert f.call_count == 0  # nothing to forecast in March
    assert [d.date for d in result.days] == days(date(2027, 3, 10), date(2027, 3, 12))
    for day in result.days:
        assert day.source.status == "historical"
        assert day.source.type == "derived" and day.source.confidence == "medium"
        assert day.source.name == "Typical for these dates (10-year average)"
        assert day.source.inputs[0].name == "Open-Meteo historical archive"
        assert day.source.attribution == ATTRIBUTION
        assert day.value is not None
        # Years 2017–2026 → 21..30 °C and 6..15 °C: averages 25.5 and 10.5.
        assert (day.value.t_max_c, day.value.t_min_c) == (25.5, 10.5)
        assert day.value.rain_prob == 30  # 3 of 10 years had ≥ 1 mm
        assert day.value.precipitation_mm == round((3 * 4.0 + 7 * 0.2) / 10, 1)
        assert (day.value.code, day.value.summary) == (1, "Mainly clear")


@respx.mock
@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("down"),
        httpx.Response(503),
        httpx.Response(429),
        httpx.Response(400, json={"error": True, "reason": "Parameter end_date is out of range"}),
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json={"daily": {"time": ["2027-03-10"]}}),
        httpx.Response(
            200,
            json={
                "daily": {
                    "time": ["2027-03-10", "2027-03-11"],
                    "temperature_2m_max": [1],
                    "temperature_2m_min": [1, 2],
                    "precipitation_sum": [0, 0],
                    "weather_code": [0, 0],
                }
            },
        ),
    ],
)
def test_failure_returns_unavailable_with_a_reason(failure: Exception | httpx.Response) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        if isinstance(failure, Exception):
            raise failure
        return failure

    respx.get(FORECAST).mock(side_effect=fail)
    respx.get(ARCHIVE).mock(side_effect=fail)
    # One day inside the window and one beyond it: both paths fail.
    result = run(weather(date(2026, 12, 20), date(2027, 3, 10) - timedelta(days=80)))

    for day in result.days:
        assert day.value is None
        assert day.source.type == "unavailable" and day.source.status == "unavailable"
        assert day.source.reason == "weather_unavailable"


# --- Forecast --------------------------------------------------------------------------------


@respx.mock
def test_dates_inside_the_window_are_the_forecast() -> None:
    f = forecast_route()
    a = archive_route()
    result = run(weather(date(2026, 12, 20), date(2026, 12, 22)))

    assert a.call_count == 0
    day = result.days[0]
    assert day.source.type == "api_live" and day.source.status == "forecast"
    assert day.source.confidence == "high" and day.source.licence == "CC-BY-4.0"
    assert day.value is not None
    assert (day.value.t_max_c, day.value.t_min_c, day.value.rain_prob) == (24.0, 9.0, 0)
    assert result.days[2].value is not None and result.days[2].value.rain_prob == 20
    q = f.calls.last.request.url.params
    assert (q["start_date"], q["end_date"], q["timezone"]) == ("2026-12-20", "2026-12-22", TZ)
    assert "precipitation_probability_max" in q["daily"]
    assert f.calls.last.request.headers["User-Agent"] == "TravelmetAI/0.1.0 (+ops@travelmet.test)"
    assert f.calls.last.request.extensions["timeout"]["read"] == SETTINGS.open_meteo_timeout_s


@respx.mock
def test_the_window_is_counted_in_the_destinations_time_zone() -> None:
    forecast_route()
    archive_route()
    # Kolkata's today is 17 Dec, so the 16th day is 1 Jan; 2 Jan is beyond the window.
    result = run(weather(date(2026, 12, 31), date(2027, 1, 3)))
    assert [d.source.status for d in result.days] == [
        "forecast",
        "forecast",
        "historical",
        "historical",
    ]


@respx.mock
def test_a_trip_across_the_edge_asks_each_service_once() -> None:
    f = forecast_route()
    a = archive_route()
    run(weather(date(2026, 12, 31), date(2027, 1, 3)))

    assert f.call_count == 1 and a.call_count == 1
    q = f.calls.last.request.url.params
    assert (q["start_date"], q["end_date"]) == ("2026-12-31", "2027-01-01")
    q = a.calls.last.request.url.params
    # The same dates in each of the previous 10 years, in one request.
    assert (q["start_date"], q["end_date"]) == ("2017-01-02", "2026-01-03")
    assert "precipitation_probability" not in q["daily"]  # the archive has none


@respx.mock
def test_when_the_forecast_fails_the_historical_average_covers_those_days() -> None:
    respx.get(FORECAST).mock(return_value=httpx.Response(503))
    archive_route()
    result = run(weather(date(2026, 12, 20), date(2026, 12, 21)))
    assert [d.source.status for d in result.days] == ["historical", "historical"]


@respx.mock
def test_a_forecast_day_without_values_falls_back_to_the_average() -> None:
    answer = forecast_answer(date(2026, 12, 20), date(2026, 12, 21))
    answer["daily"]["temperature_2m_max"][1] = None
    respx.get(FORECAST).respond(json=answer)
    archive_route()
    result = run(weather(date(2026, 12, 20), date(2026, 12, 21)))
    assert [d.source.status for d in result.days] == ["forecast", "historical"]


# --- Historical details ---------------------------------------------------------------------


@respx.mock
def test_too_few_past_years_is_unavailable_not_a_guess() -> None:
    archive_route(skip={2017, 2018, 2019, 2020, 2021, 2022})  # 4 years left
    result = run(weather(date(2027, 3, 10), date(2027, 3, 10)))
    assert result.days[0].value is None and result.days[0].source.status == "unavailable"


@respx.mock
def test_five_past_years_are_enough() -> None:
    archive_route(skip={2017, 2018, 2019, 2020, 2021})
    day = run(weather(date(2027, 3, 10), date(2027, 3, 10))).days[0]
    assert day.value is not None and day.value.t_max_c == 28.0  # 2022–2026 → 26..30


def test_29_february_uses_the_28th_in_other_years() -> None:
    assert same_day(2026, date(2028, 2, 29)) == date(2026, 2, 28)
    assert same_day(2024, date(2028, 2, 29)) == date(2024, 2, 29)


@respx.mock
def test_the_most_common_weather_code_describes_a_typical_day() -> None:
    archive_route(rainy_years={2017, 2018, 2019, 2020, 2021, 2022})
    day = run(weather(date(2027, 3, 10), date(2027, 3, 10))).days[0]
    assert day.value is not None
    assert (day.value.code, day.value.summary, day.value.rain_prob) == (61, "Light rain", 60)


# --- Edges and caching ------------------------------------------------------------------------


def test_today_falls_back_to_utc_for_an_unknown_or_missing_zone() -> None:
    assert today_in("Asia/Kolkata", NOW) == date(2026, 12, 17)
    assert today_in(None, NOW) == date(2026, 12, 16)
    assert today_in("Mars/Olympus", NOW) == date(2026, 12, 16)


def test_dates_must_run_forward() -> None:
    with pytest.raises(ValueError):
        run(weather(date(2027, 3, 12), date(2027, 3, 10)))


@respx.mock
def test_answers_are_cached_with_their_own_ttls_and_failures_are_not() -> None:
    f = respx.get(FORECAST).mock(
        side_effect=[httpx.Response(503)] * 3
        + [httpx.Response(200, json=forecast_answer(date(2026, 12, 20), date(2026, 12, 20)))]
    )
    archive_route()
    cache = MemoryCache()
    run(weather(date(2026, 12, 20), date(2026, 12, 20), cache))  # forecast fails, archive answers
    assert len(cache.entries) == 1 and cache.ttls == [timedelta(days=30)]

    first = run(weather(date(2026, 12, 20), date(2026, 12, 20), cache))
    second = run(weather(date(2026, 12, 20), date(2026, 12, 20), cache))
    assert first.days[0].source.status == "forecast" and second == first
    assert f.call_count == 4
    assert cache.ttls[1] == timedelta(hours=3)


@respx.mock
def test_a_corrupt_cache_entry_is_fetched_again() -> None:
    a = archive_route()
    cache = MemoryCache()
    run(weather(date(2027, 3, 10), date(2027, 3, 10), cache))
    cache.entries[next(iter(cache.entries))] = {"answer": {"daily": "garbage"}}
    assert run(weather(date(2027, 3, 10), date(2027, 3, 10), cache)).days[0].value is not None
    assert a.call_count == 2
