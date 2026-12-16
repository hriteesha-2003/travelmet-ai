"""T-211 check: the Frankfurter adapter with mocked HTTP (respx). An unsupported currency
returns `unavailable`; a rate is stored with its date (DATA-06, E09, E23).

Frankfurter answers here are hand-made in its JSON shape, not recorded data.
"""

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.integrations.base import Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.fx import FrankfurterRates, FxRate
from app.modules.trips.options import CURRENCIES

BASE = "https://fx.test/v1"
LATEST = f"{BASE}/latest"
LIST = f"{BASE}/currencies"
SETTINGS = Settings(
    app_env="test",
    frankfurter_base_url=BASE,
    adapter_backoff_s=0,
    contact_email="ops@travelmet.test",
)
# Frankfurter's list as of 2026-12-16 (BGN no longer published).
SUPPORTED = {
    "AUD": "Australian Dollar", "BRL": "Brazilian Real", "CAD": "Canadian Dollar",
    "CHF": "Swiss Franc", "CNY": "Chinese Renminbi Yuan", "CZK": "Czech Koruna",
    "DKK": "Danish Krone", "EUR": "Euro", "GBP": "British Pound", "HKD": "Hong Kong Dollar",
    "HUF": "Hungarian Forint", "IDR": "Indonesian Rupiah", "ILS": "Israeli New Shekel",
    "INR": "Indian Rupee", "ISK": "Icelandic Króna", "JPY": "Japanese Yen",
    "KRW": "South Korean Won", "MXN": "Mexican Peso", "MYR": "Malaysian Ringgit",
    "NOK": "Norwegian Krone", "NZD": "New Zealand Dollar", "PHP": "Philippine Peso",
    "PLN": "Polish Złoty", "RON": "Romanian Leu", "SEK": "Swedish Krona",
    "SGD": "Singapore Dollar", "THB": "Thai Baht", "TRY": "Turkish Lira",
    "USD": "United States Dollar", "ZAR": "South African Rand",
}  # fmt: skip
SGD_INR = {"amount": 1.0, "base": "SGD", "date": "2026-12-15", "rates": {"INR": 70.715}}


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


async def rate(base: str = "SGD", quote: str = "INR", cache: Any = None) -> FxRate | Unavailable:
    async with make_http_client(SETTINGS) as client:
        return await FrankfurterRates(
            client=client, cache=cache or NoCache(), settings=SETTINGS
        ).rate(base, quote)


def ok(result: FxRate | Unavailable) -> FxRate:
    assert isinstance(result, FxRate), result
    return result


# --- The T-211 check ------------------------------------------------------------------------


@respx.mock
@pytest.mark.parametrize(("base", "quote"), [("BGN", "INR"), ("SGD", "XYZ"), ("VND", "USD")])
def test_unsupported_currency_returns_unavailable(base: str, quote: str) -> None:
    respx.get(LIST).respond(json=SUPPORTED)
    latest = respx.get(LATEST).respond(json=SGD_INR)
    result = run(rate(base, quote))

    assert isinstance(result, Unavailable)
    assert (result.provider, result.reason) == ("frankfurter", "currency_unsupported")
    assert latest.call_count == 0  # no point asking for a rate that is not published


@respx.mock
def test_unknown_currency_is_unsupported_even_when_the_list_is_unreachable() -> None:
    respx.get(LIST).mock(return_value=httpx.Response(503))
    respx.get(LATEST).mock(return_value=httpx.Response(404, json={"message": "not found"}))
    result = run(rate("XYZ", "INR"))
    assert isinstance(result, Unavailable) and result.reason == "currency_unsupported"


@pytest.mark.parametrize("code", ["", "S", "SGDX", "12A", "€"])
def test_malformed_codes_are_unsupported_without_a_request(code: str) -> None:
    result = run(rate(code, "INR"))
    assert isinstance(result, Unavailable) and result.reason == "currency_unsupported"


def test_every_trip_currency_has_a_published_rate() -> None:
    """The trip form only offers currencies the FX source publishes (§8.3)."""
    assert CURRENCIES == set(SUPPORTED)


# --- Rates with their date ------------------------------------------------------------------


@respx.mock
def test_rate_is_stored_exactly_with_its_publication_date_and_source() -> None:
    respx.get(LIST).respond(json=SUPPORTED)
    latest = respx.get(LATEST).respond(json=SGD_INR)
    fx = ok(run(rate("sgd", " inr ")))

    assert (fx.base, fx.quote, fx.rate, fx.rate_date) == (
        "SGD",
        "INR",
        Decimal("70.715"),
        date(2026, 12, 15),
    )
    assert fx.source.type == "api_live" and fx.source.name == "Frankfurter"
    assert fx.source.status == "verified" and fx.source.confidence == "high"
    assert fx.source.retrieved_at is not None
    assert fx.source.attribution is not None and "European Central Bank" in fx.source.attribution
    q = latest.calls.last.request.url.params
    assert (q["base"], q["symbols"]) == ("SGD", "INR")
    assert (
        latest.calls.last.request.headers["User-Agent"] == "TravelmetAI/0.1.0 (+ops@travelmet.test)"
    )
    assert latest.calls.last.request.extensions["timeout"]["read"] == SETTINGS.frankfurter_timeout_s


@respx.mock
def test_rate_is_a_string_in_json_exactly_as_published() -> None:
    respx.get(LIST).respond(json=SUPPORTED)
    respx.get(LATEST).respond(json={**SGD_INR, "rates": {"INR": 0.76867}})
    dumped = ok(run(rate())).model_dump(mode="json")
    assert dumped["rate"] == "0.76867" and dumped["rate_date"] == "2026-12-15"


def test_same_currency_needs_no_request() -> None:
    fx = ok(run(rate("INR", "INR")))
    assert fx.rate == 1 and fx.rate_date is None and fx.source.type == "derived"


# --- Failures (E23: conversion unavailable) ----------------------------------------------------


@respx.mock
@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("down"),
        httpx.Response(503),
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json={"base": "SGD", "date": "2026-12-15", "rates": {}}),
        httpx.Response(200, json={"base": "USD", "date": "2026-12-15", "rates": {"INR": 88.1}}),
        httpx.Response(200, json={"base": "SGD", "date": "2026-12-15", "rates": {"INR": 0}}),
        httpx.Response(200, json={"base": "SGD", "date": "yesterday", "rates": {"INR": 70.7}}),
    ],
)
def test_failure_is_fx_unavailable_and_not_cached(failure: Exception | httpx.Response) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        if isinstance(failure, Exception):
            raise failure
        return failure

    respx.get(LIST).respond(json=SUPPORTED)
    respx.get(LATEST).mock(side_effect=reply)
    cache = MemoryCache()
    result = run(rate(cache=cache))

    assert isinstance(result, Unavailable) and result.reason == "fx_unavailable"
    assert list(cache.entries.values()) == [sorted(SUPPORTED)]  # only the currency list


@respx.mock
def test_a_busy_server_is_retried() -> None:
    respx.get(LIST).respond(json=SUPPORTED)
    latest = respx.get(LATEST).mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=SGD_INR)]
    )
    assert ok(run(rate())).rate == Decimal("70.715")
    assert latest.call_count == 2


@respx.mock
def test_a_bad_currency_list_does_not_block_a_rate() -> None:
    respx.get(LIST).respond(json={"not": "codes"})
    respx.get(LATEST).respond(json=SGD_INR)
    assert ok(run(rate())).rate_date == date(2026, 12, 15)


# --- Caching ---------------------------------------------------------------------------------


@respx.mock
def test_rates_are_cached_12_hours_and_the_list_7_days() -> None:
    lst = respx.get(LIST).respond(json=SUPPORTED)
    latest = respx.get(LATEST).respond(json=SGD_INR)
    cache = MemoryCache()
    first = ok(run(rate(cache=cache)))
    second = ok(run(rate(cache=cache)))

    assert second == first  # same retrieved_at: the cached value is what was fetched
    assert (lst.call_count, latest.call_count) == (1, 1)
    assert sorted(cache.ttls) == [timedelta(hours=12), timedelta(days=7)]


@respx.mock
def test_a_corrupt_cache_entry_is_fetched_again() -> None:
    respx.get(LIST).respond(json=SUPPORTED)
    latest = respx.get(LATEST).respond(json=SGD_INR)
    cache = MemoryCache()
    run(rate(cache=cache))
    for key, value in cache.entries.items():
        if isinstance(value, dict):
            cache.entries[key] = {"rate": "lots"}
    assert ok(run(rate(cache=cache))).rate == Decimal("70.715")
    assert latest.call_count == 2
