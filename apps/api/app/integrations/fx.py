"""Exchange rates with their date via Frankfurter (DATA-06, D-13, T-211).

`FrankfurterRates.rate("SGD", "INR")` returns an `FxRate`: the rate as a Decimal, the
date the ECB published it (working days only, so it can be a few days old), and a
SourceRef. It never raises: an unsupported currency is `Unavailable` with reason
`currency_unsupported`, any other failure `fx_unavailable`. The budget then keeps
amounts in the local currency and marks conversion unavailable (E23, §15).
"""

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError, field_serializer

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.provenance import SourceRef
from app.integrations.base import Unavailable, get_json
from app.integrations.cache import Cache, MongoCache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "frankfurter"
UNSUPPORTED = "currency_unsupported"
UNAVAILABLE = "fx_unavailable"
NAME = "Frankfurter"
ATTRIBUTION = "Exchange rates by Frankfurter (European Central Bank reference rates)"
CURRENCIES_TTL = timedelta(days=7)  # the list changes rarely (BGN left in 2026)


class FxRate(BaseModel):
    """1 `base` = `rate` `quote`, as published on `rate_date` (§12.4 `fx`)."""

    base: str
    quote: str
    rate: Decimal  # exact; serialised as a string so no float rounding creeps in
    rate_date: date | None  # None only for the same currency (no conversion)
    source: SourceRef

    @field_serializer("rate")
    def _rate_as_string(self, rate: Decimal) -> str:
        return str(rate)


class _Latest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    base: str
    date: date
    rates: dict[str, Decimal]


def same_currency(code: str) -> FxRate:
    return FxRate(
        base=code,
        quote=code,
        rate=Decimal(1),
        rate_date=None,
        source=SourceRef(
            type="derived", name="Same currency", status="verified", confidence="high"
        ),
    )


def _normalise(code: str) -> str | None:
    code = code.strip().upper()
    return code if len(code) == 3 and code.isalpha() else None


class FrankfurterRates:
    def __init__(self, *, client: httpx.AsyncClient, cache: Cache, settings: Settings) -> None:
        self._client = client
        self._cache = cache
        self._settings = settings

    async def rate(self, base: str, quote: str) -> FxRate | Unavailable:
        b, q = _normalise(base), _normalise(quote)
        if b is None or q is None:
            return Unavailable(PROVIDER, UNSUPPORTED, "Not a currency code.")
        if b == q:
            return same_currency(b)

        supported = await self.currencies()
        if supported is not None and (b not in supported or q not in supported):
            missing = ", ".join(c for c in (b, q) if c not in supported)
            return Unavailable(
                PROVIDER, UNSUPPORTED, f"No exchange rate is published for {missing}."
            )

        key = cache_key(PROVIDER, {"kind": "latest", "base": b, "quote": q})
        cached = await self._cache.get(key)
        if cached is not None:
            try:
                return FxRate.model_validate(cached)
            except ValidationError:
                logger.warning("fx_cache_entry_invalid")

        url = f"{self._base}/latest"
        raw = await self._get(url, [("base", b), ("symbols", q)])
        if isinstance(raw, Unavailable):
            # Frankfurter answers 404 for a currency it does not know (when the list
            # itself could not be read).
            reason = UNSUPPORTED if raw.message.endswith("404.") else UNAVAILABLE
            return Unavailable(PROVIDER, reason, raw.message)
        try:
            latest = _Latest.model_validate(raw)
            value = latest.rates[q]
            if latest.base != b or not value.is_finite() or value <= 0:
                raise ValueError("bad rate")
        except (ValidationError, KeyError, ValueError, InvalidOperation):
            logger.warning("fx_bad_response")
            return Unavailable(PROVIDER, UNAVAILABLE, "Frankfurter sent an unexpected answer.")

        result = FxRate(
            base=b,
            quote=q,
            rate=value,
            rate_date=latest.date,
            source=SourceRef(
                type="api_live",
                name=NAME,
                url=f"{url}?base={b}&symbols={q}",
                retrieved_at=datetime.now(UTC).replace(microsecond=0),
                status="verified",
                confidence="high",
                attribution=ATTRIBUTION,
            ),
        )
        await self._cache.set(
            key,
            provider=PROVIDER,
            value=result.model_dump(mode="json"),
            ttl=timedelta(hours=self._settings.fx_cache_ttl_hours),
        )
        return result

    async def currencies(self) -> frozenset[str] | None:
        """Codes Frankfurter publishes, or None if the list cannot be read right now."""
        key = cache_key(PROVIDER, {"kind": "currencies"})
        cached = await self._cache.get(key)
        if isinstance(cached, list) and cached:
            return frozenset(cached)
        raw = await self._get(f"{self._base}/currencies", [])
        if not isinstance(raw, dict) or not raw or not all(_normalise(k) == k for k in raw):
            return None
        codes = sorted(raw)
        await self._cache.set(key, provider=PROVIDER, value=codes, ttl=CURRENCIES_TTL)
        return frozenset(codes)

    @property
    def _base(self) -> str:
        return self._settings.frankfurter_base_url.rstrip("/")

    async def _get(self, url: str, params: list[tuple[str, str]]) -> Any | Unavailable:
        raw = await get_json(
            self._client,
            url,
            provider=PROVIDER,
            params=params,
            timeout_s=self._settings.frankfurter_timeout_s,
            retries=self._settings.adapter_retries,
            backoff_s=self._settings.adapter_backoff_s,
        )
        if isinstance(raw, Unavailable):
            logger.warning("fx_unavailable", extra={"reason": raw.reason})
        return raw


# --- FastAPI dependency (the budget node uses the class directly) ------------------------


def get_rates(request: Request, db: DbDep, settings: SettingsDep) -> FrankfurterRates:
    return FrankfurterRates(client=request.app.state.http, cache=MongoCache(db), settings=settings)


RatesDep = Annotated[FrankfurterRates, Depends(get_rates)]
