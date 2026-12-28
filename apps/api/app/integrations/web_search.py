"""Web search via Tavily (ADR 0078): the pages a destination's prices are read from.

`TavilySearch.search("Darjeeling taxi fare per km INR")` returns the pages found, each
with its address, title and the passages Tavily quotes from it. It never raises: any
failure, a used-up quota included, is `Unavailable`, and the trip is then planned
without prices. Answers are kept in the `cache` collection, so trips to the same place
share them. A query names a destination, a sight and a price; nothing about the traveller.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from app.core.config import Settings
from app.integrations.base import Unavailable, request_json
from app.integrations.cache import Cache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "tavily"
MAX_RESULTS = 5
# Posts and uploads rather than pages someone keeps up to date.
EXCLUDED = [
    "facebook.com", "instagram.com", "pinterest.com", "quora.com", "reddit.com", "scribd.com",
    "tiktok.com", "x.com", "youtube.com",
]  # fmt: skip
MAX_TEXT = 6000  # characters kept of one page


class WebPage(BaseModel):
    url: str
    title: str
    text: str


class SearchResult(BaseModel):
    pages: list[WebPage]
    retrieved_at: datetime


class _Hit(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str
    title: str | None = None
    content: str | None = None


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[_Hit]


class TavilySearch:
    def __init__(
        self, *, client: httpx.AsyncClient, cache: Cache, settings: Settings, api_key: SecretStr
    ) -> None:
        self._client = client
        self._cache = cache
        self._settings = settings
        self._api_key = api_key

    async def search(self, query: str) -> SearchResult | Unavailable:
        key = cache_key(PROVIDER, {"query": query, "max_results": MAX_RESULTS, "without": EXCLUDED})
        cached = await self._cache.get(key)
        if cached is not None:
            try:
                return SearchResult.model_validate(cached)
            except ValidationError:
                logger.warning("web_search_cache_entry_invalid")
        raw = await self._post(query)
        if isinstance(raw, Unavailable):
            logger.warning("web_search_unavailable", extra={"reason": raw.reason})
            return raw
        try:
            hits = _Response.model_validate(raw).results
        except ValidationError:
            logger.warning("web_search_bad_response")
            return Unavailable(PROVIDER, "provider_bad_response", "Unexpected search answer.")
        found = SearchResult(
            pages=[
                WebPage(url=h.url, title=(h.title or "")[:200], text=(h.content or "")[:MAX_TEXT])
                for h in hits
                if h.url.startswith(("https://", "http://")) and len(h.url) <= 500
            ],
            retrieved_at=datetime.now(UTC).replace(microsecond=0),
        )
        await self._cache.set(
            key,
            provider=PROVIDER,
            value=found.model_dump(mode="json"),
            ttl=timedelta(days=self._settings.web_prices_cache_days),
        )
        return found

    async def _post(self, query: str) -> Any | Unavailable:
        return await request_json(
            self._client,
            "POST",
            f"{self._settings.tavily_base_url.rstrip('/')}/search",
            provider=PROVIDER,
            json_body={
                "query": query,
                "max_results": MAX_RESULTS,
                "search_depth": "basic",
                "exclude_domains": EXCLUDED,
            },
            headers={"Authorization": f"Bearer {self._api_key.get_secret_value()}"},
            timeout_s=self._settings.tavily_timeout_s,
            retries=self._settings.adapter_retries,
            backoff_s=self._settings.adapter_backoff_s,
        )
