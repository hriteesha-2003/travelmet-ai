"""Shared adapter plumbing: `Unavailable`, the HTTP client, retries, throttling."""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"


@dataclass(frozen=True)
class Unavailable:
    """An adapter's honest "no data". Callers decide whether that is fatal (D-21).

    `reason` is a stable code, e.g. provider_timeout, provider_error,
    provider_bad_response, provider_rate_limited.
    """

    provider: str
    reason: str
    message: str


def user_agent(settings: Settings) -> str:
    """Identifies us to public services, with a way to reach the operator (DATA-12)."""
    contact = settings.contact_email or "contact not configured"
    return f"TravelmetAI/{APP_VERSION} (+{contact})"


def make_http_client(settings: Settings) -> httpx.AsyncClient:
    """One shared client per process: connection reuse and the same headers everywhere.

    Timeouts are set per request by each adapter (§13.3 gives each service its own).
    """
    return httpx.AsyncClient(
        headers={"User-Agent": user_agent(settings), "Accept": "application/json"},
        follow_redirects=False,
    )


class Throttle:
    """At most one request per `min_interval_s` (per process), to stay polite."""

    def __init__(self, min_interval_s: float) -> None:
        self._min_interval_s = min_interval_s
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        if self._min_interval_s <= 0:
            return
        async with self._lock:
            delay = self._last + self._min_interval_s - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


RETRYABLE_STATUS = {429, 500, 502, 503, 504}


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    provider: str,
    params: list[tuple[str, str]],  # a list, so a key can repeat (layer=a&layer=b)
    timeout_s: float,
    retries: int,
    backoff_s: float,
    throttle: Throttle | None = None,
    retry_rate_limited: bool = True,
) -> Any | Unavailable:
    """GET a JSON document with timeout, retries and backoff. Never raises."""
    return await request_json(
        client,
        "GET",
        url,
        provider=provider,
        params=params,
        timeout_s=timeout_s,
        retries=retries,
        backoff_s=backoff_s,
        throttle=throttle,
        retry_rate_limited=retry_rate_limited,
    )


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    provider: str,
    params: list[tuple[str, str]] | None = None,
    form: dict[str, str] | None = None,  # sent as a form body (POST)
    json_body: dict[str, Any] | None = None,  # or as JSON
    headers: dict[str, str] | None = None,  # beside the client's own; never logged
    timeout_s: float,
    retries: int,
    backoff_s: float,
    throttle: Throttle | None = None,
    retry_rate_limited: bool = True,
) -> Any | Unavailable:
    """Fetch a JSON document with timeout, retries and backoff. Never raises.

    Retries timeouts, connection errors, 429 and 5xx; other 4xx answers are final.
    With `retry_rate_limited=False` a 429 is final too, for a provider that asks for a
    longer wait than any backoff here (Wikimedia, ADR 0069).
    """
    attempts = retries + 1
    last: Unavailable = Unavailable(provider, "provider_error", "No attempt was made.")
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            await asyncio.sleep(backoff_s * 2 ** (attempt - 2))
        if throttle:
            await throttle.wait()
        started = time.perf_counter()
        retryable = True
        try:
            response = await client.request(
                method,
                url,
                params=tuple(params or ()),
                data=form,
                json=json_body,
                headers=headers,
                timeout=timeout_s,
            )
        except httpx.TimeoutException:
            last = Unavailable(provider, "provider_timeout", f"{provider} did not answer in time.")
            outcome = "timeout"
        except httpx.HTTPError as exc:
            last = Unavailable(provider, "provider_error", f"{provider} could not be reached.")
            outcome = type(exc).__name__
        else:
            if response.status_code == 200:
                try:
                    return response.json()
                except ValueError:
                    return Unavailable(
                        provider, "provider_bad_response", f"{provider} sent invalid JSON."
                    )
            reason = "provider_rate_limited" if response.status_code == 429 else "provider_error"
            last = Unavailable(provider, reason, f"{provider} answered {response.status_code}.")
            outcome = str(response.status_code)
            retryable = response.status_code in RETRYABLE_STATUS and (
                retry_rate_limited or response.status_code != 429
            )
        logger.info(
            "adapter_attempt_failed",
            extra={
                "provider": provider,
                "attempt": attempt,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        if not retryable:
            break
    return last
