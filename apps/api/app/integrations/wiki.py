"""Descriptions from Wikidata and Wikipedia, photos from Wikimedia Commons
(DATA-03, DATA-11, §8.9, T-207).

`WikiSource.about(qid)` returns what is known about one Wikidata item, for a place
with a `wikidata` tag:

- **description:** Wikipedia's summary excerpt (CC BY-SA, shown as an excerpt with its
  link and licence), else Wikidata's short description (CC0, credited anyway).
- **photo:** the item's image (P18) from Commons, only when the file's own licence is on
  the allowlist (public domain, CC0, CC BY, CC BY-SA). Author, licence and file page
  are kept for the photo credit. Any other licence, or one that can't be read, means
  no photo. Never a guess (`allowed_licence`).

It never raises: a failure, or nothing found, gives None, and the stop shows its OSM
facts only (§8.3 fallback). Complete answers are cached for 30 days; one that lost a
part to a failure is used once and not kept.

Wikimedia's limits (ADR 0069): at most 200 requests a minute, below 5 a second. After a
429 nothing is sent to Wikimedia for a minute, and those stops go without.
"""

import html
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import quote

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, SettingsDep
from app.core.db import DbDep
from app.core.licences import allowed_licence
from app.core.provenance import SourceRef
from app.integrations.base import Throttle, Unavailable, get_json
from app.integrations.cache import Cache, MongoCache, cache_key

logger = logging.getLogger(__name__)

PROVIDER = "wikimedia"
WIKIDATA = "https://www.wikidata.org/w/api.php"
SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"
COMMONS = "https://commons.wikimedia.org/w/api.php"
UPLOAD_HOST = "https://upload.wikimedia.org/"
THUMB_HOST = "https://thumb.wikimedia.org/"
TTL = timedelta(days=30)
TIMEOUT_S, RETRIES, BACKOFF_S = 8.0, 1, 0.5
MIN_INTERVAL_S = 0.3  # 200 a minute at most: Wikimedia's limit for an identified client
PAUSE_S = 60.0  # after a 429: the limits are per minute; a retry must wait 5 s or more
QID = re.compile(r"^Q[1-9][0-9]{0,11}$")
FAME_BATCH = 50  # items Wikidata answers for in one request
MAX_TEXT = 600  # the excerpt is cut at a sentence end, never rewritten (§8.9)
# A credit that sends the reader elsewhere ("see above", "see below"): a montage's,
# whose authors are listed on its own Commons page. Shown beside the photo it credits
# no one, so such a photo is not kept (ADR 0073).
ELSEWHERE = re.compile(r"^\s*see (above|below)\b", re.IGNORECASE)
THUMB_WIDTH = 640


class Description(BaseModel):
    text: str
    source: SourceRef  # wikipedia (licence CC BY-SA) or wikidata (CC0)


class Photo(BaseModel):
    url: str  # a Commons thumbnail
    file_page: str  # the file's page on Commons
    author: str
    licence: str  # as Commons names it, e.g. "CC BY-SA 4.0"
    source: SourceRef  # wikimedia_commons, with licence and attribution


class About(BaseModel):
    description: Description | None = None
    photo: Photo | None = None


def _plain(markup: str | None) -> str:
    """Commons metadata is HTML: text only, entities decoded, on one line."""
    text = re.sub(r"<[^>]+>", " ", markup or "")
    return " ".join(html.unescape(text).split())


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= MAX_TEXT:
        return text
    cut = text[:MAX_TEXT]
    end = cut.rfind(". ")
    return cut[: end + 1] if end > 0 else cut.rstrip() + "…"


@dataclass
class _Attempt:
    """Whether any request for one item failed: its answer is then not cached."""

    failed: bool = False


class WikiSource:
    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        cache: Cache,
        settings: Settings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._cache = cache
        self._settings = settings
        self._throttle = Throttle(MIN_INTERVAL_S)
        self._clock = clock
        self._paused_until = 0.0

    async def about(self, qid: str) -> About | None:
        if not QID.match(qid):
            return None
        key = cache_key(PROVIDER, {"kind": "about", "qid": qid})
        cached = await self._cache.get(key)
        if cached is not None:
            try:
                about = About.model_validate(cached)
            except ValidationError:
                logger.warning("wiki_cache_entry_invalid")
            else:
                # A photo cached before ELSEWHERE was checked is dropped on the way out.
                if about.photo is not None and ELSEWHERE.match(about.photo.author):
                    about = about.model_copy(update={"photo": None})
                return about
        if self._paused():
            return None  # rate limited a moment ago: not asked, tried again next time
        attempt = _Attempt()
        found = await self._fetch(qid, attempt)
        if found is None:
            return None
        if not attempt.failed:
            value = found.model_dump(mode="json")
            await self._cache.set(key, provider=PROVIDER, value=value, ttl=TTL)
        return found

    async def fame(self, qids: list[str]) -> dict[str, int]:
        """How many Wikipedia and sister-site pages each item has, in every language: a
        measure of how widely known a place is (ADR 0079). An item left out is unknown;
        after a failure nothing more is asked and the rest are unknown."""
        wanted = sorted({q for q in qids if QID.match(q)})
        if not wanted:
            return {}
        key = cache_key(PROVIDER, {"kind": "fame", "qids": wanted})
        cached = await self._cache.get(key)
        if isinstance(cached, dict):
            return {q: n for q, n in cached.items() if isinstance(n, int)}
        attempt, found = _Attempt(), dict[str, int]()
        for i in range(0, len(wanted), FAME_BATCH):
            batch = "|".join(wanted[i : i + FAME_BATCH])
            params = [("action", "query"), ("prop", "pageprops"), ("ppprop", "wb-sitelinks"),
                      ("titles", batch), ("format", "json")]  # fmt: skip
            raw = await self._get(WIKIDATA, params, attempt)
            if raw is None:
                return found
            for page in ((raw.get("query") or {}).get("pages") or {}).values():
                count = str((page.get("pageprops") or {}).get("wb-sitelinks", ""))
                if count.isdigit():
                    found[str(page.get("title"))] = int(count)
        await self._cache.set(key, provider=PROVIDER, value=found, ttl=TTL)
        return found

    def _paused(self) -> bool:
        return self._clock() < self._paused_until

    async def _fetch(self, qid: str, attempt: _Attempt) -> About | None:
        params = [("action", "wbgetentities"), ("ids", qid), ("format", "json"),
                  ("props", "descriptions|claims|sitelinks"), ("languages", "en"),
                  ("sitefilter", "enwiki")]  # fmt: skip
        raw = await self._get(WIKIDATA, params, attempt)
        if raw is None:
            return None  # a failure: not cached, tried again next time
        entity = (raw.get("entities") or {}).get(qid) or {}
        now = datetime.now(UTC).replace(microsecond=0)
        title = ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("title")
        description = await self._summary(title, now, attempt) if title else None
        if description is None:
            short = ((entity.get("descriptions") or {}).get("en") or {}).get("value")
            if short:
                description = Description(
                    text=_excerpt(short),
                    source=SourceRef(
                        type="wikidata",
                        name="Wikidata",
                        url=f"https://www.wikidata.org/wiki/{qid}",
                        retrieved_at=now,
                        status="verified",
                        confidence="medium",
                        licence="CC0-1.0",
                        attribution="Wikidata",
                    ),  # fmt: skip
                )
        claims = (entity.get("claims") or {}).get("P18") or []
        filename = None
        if claims:
            value = ((claims[0].get("mainsnak") or {}).get("datavalue") or {}).get("value")
            filename = value if isinstance(value, str) else None
        photo = await self._photo(filename, now, attempt) if filename else None
        return About(description=description, photo=photo)

    async def _summary(self, title: str, now: datetime, attempt: _Attempt) -> Description | None:
        raw = await self._get(SUMMARY + quote(title.replace(" ", "_"), safe=""), [], attempt)
        if raw is None or raw.get("type") not in ("standard", None):
            return None  # a disambiguation page or an error: no excerpt
        text = raw.get("extract")
        page = ((raw.get("content_urls") or {}).get("desktop") or {}).get("page")
        if not isinstance(text, str) or not text.strip() or not isinstance(page, str):
            return None
        return Description(
            text=_excerpt(text),
            source=SourceRef(
                type="wikipedia",
                name="Wikipedia",
                url=page,
                retrieved_at=now,
                status="verified",
                confidence="medium",
                licence="CC BY-SA 4.0",
                attribution="Excerpt from Wikipedia",
            ),  # fmt: skip
        )

    @staticmethod
    def _upload_url(url: object) -> str | None:
        """The photo's address on upload.wikimedia.org, the one image host the web app's
        CSP allows (§16.7). Commons now answers thumbnails on thumb.wikimedia.org (seen
        2026-12-26), with tracking parameters; upload.wikimedia.org serves the same path.
        """
        if not isinstance(url, str):
            return None
        url = url.split("?", 1)[0]
        if url.startswith(THUMB_HOST):
            url = UPLOAD_HOST + url.removeprefix(THUMB_HOST)
        return url if url.startswith(UPLOAD_HOST) else None

    async def _photo(self, filename: str, now: datetime, attempt: _Attempt) -> Photo | None:
        params = [("action", "query"), ("titles", f"File:{filename}"), ("prop", "imageinfo"),
                  ("iiprop", "url|extmetadata"), ("iiurlwidth", str(THUMB_WIDTH)),
                  ("format", "json")]  # fmt: skip
        raw = await self._get(COMMONS, params, attempt)
        pages = ((raw or {}).get("query") or {}).get("pages") or {}
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            licence = allowed_licence((meta.get("LicenseShortName") or {}).get("value"))
            url = self._upload_url(info.get("thumburl") or info.get("url"))
            file_page = info.get("descriptionurl")
            author = _plain((meta.get("Artist") or {}).get("value"))[:200]
            if licence is None or not author or ELSEWHERE.match(author):
                return None  # §8.9: no allowed licence, or no one to credit: no photo
            if url is None:
                return None
            if not (
                isinstance(file_page, str)
                and file_page.startswith("https://commons.wikimedia.org/")
            ):
                return None
            return Photo(
                url=url, file_page=file_page, author=author, licence=licence,
                source=SourceRef(type="wikimedia_commons", name="Wikimedia Commons", url=file_page,
                                 retrieved_at=now, status="verified", confidence="high",
                                 licence=licence, attribution=f"{author} · {licence}"),
            )  # fmt: skip
        return None

    async def _get(
        self, url: str, params: list[tuple[str, str]], attempt: _Attempt
    ) -> dict[str, Any] | None:
        if self._paused():
            attempt.failed = True
            return None
        raw = await get_json(self._client, url, provider=PROVIDER, params=params,
                             timeout_s=TIMEOUT_S, retries=RETRIES, backoff_s=BACKOFF_S,
                             throttle=self._throttle, retry_rate_limited=False)  # fmt: skip
        if isinstance(raw, Unavailable) or not isinstance(raw, dict):
            attempt.failed = True
            if isinstance(raw, Unavailable) and raw.reason == "provider_rate_limited":
                self._paused_until = self._clock() + PAUSE_S
                logger.warning("wiki_rate_limited", extra={"pause_s": PAUSE_S})
            elif isinstance(raw, Unavailable):
                logger.info("wiki_unavailable", extra={"reason": raw.reason})
            return None
        return raw


# --- FastAPI dependency (the worker builds the class itself) -------------------------------


def get_wiki(request: Request, db: DbDep, settings: SettingsDep) -> WikiSource:
    """ADR 0073: the landing page's city photos and summaries, through the same cache."""
    return WikiSource(client=request.app.state.http, cache=MongoCache(db), settings=settings)


WikiDep = Annotated[WikiSource, Depends(get_wiki)]
