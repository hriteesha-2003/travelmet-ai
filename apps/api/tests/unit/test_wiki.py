"""T-207 check: descriptions from Wikidata and Wikipedia, photos from Commons with a
licence allowlist; a non-allowlisted image is never shown (DATA-03, DATA-11, §8.9).

HTTP is mocked with respx. The answers are hand-made in each API's JSON shape, not
recorded data.
"""

import asyncio
from datetime import timedelta
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.licences import allowed_licence
from app.integrations.base import make_http_client
from app.integrations.cache import Cache, NoCache
from app.integrations.wiki import (
    COMMONS,
    MIN_INTERVAL_S,
    PAUSE_S,
    SUMMARY,
    WIKIDATA,
    About,
    WikiSource,
)

SETTINGS = Settings(app_env="test", adapter_backoff_s=0)
QID = "Q1092538"
THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Amber.jpg/640px-Amber.jpg"
FILE_PAGE = "https://commons.wikimedia.org/wiki/File:Amber.jpg"


@pytest.mark.parametrize(
    "name",
    ["Public domain", "PD-old", "CC0", "CC0 1.0", "CC BY 2.0", "CC BY-SA 4.0", "CC-BY-SA 3.0",
     "CC BY-SA", "cc by 4.0"],
)  # fmt: skip
def test_allowlisted_licences_are_kept(name: str) -> None:
    assert allowed_licence(name) == " ".join(name.split())


@pytest.mark.parametrize(
    "name",
    [None, "", "CC BY-NC 2.0", "CC BY-NC-SA 4.0", "CC BY-ND 4.0", "GFDL", "Fair use",
     "All rights reserved", "Copyrighted free use", "CC BY-SA 4.0 or GFDL-NC", "Non-free"],
)  # fmt: skip
def test_anything_else_is_refused(name: str | None) -> None:
    assert allowed_licence(name) is None


def entity(*, title: str | None = "Amber Fort", image: str | None = "Amber.jpg") -> dict[str, Any]:
    body: dict[str, Any] = {
        "descriptions": {"en": {"value": "fort in Rajasthan, India"}},
        "claims": {},
    }
    if title:
        body["sitelinks"] = {"enwiki": {"title": title}}
    if image:
        body["claims"]["P18"] = [{"mainsnak": {"datavalue": {"value": image}}}]
    return {"entities": {QID: body}}


def commons(
    licence: str,
    artist: str = '<a href="//commons.wikimedia.org/wiki/User:Ravi">Ravi K</a>',
    thumb: str = THUMB,
) -> dict[str, Any]:
    info = {
        "thumburl": thumb,
        "url": THUMB,
        "descriptionurl": FILE_PAGE,
        "extmetadata": {"LicenseShortName": {"value": licence}, "Artist": {"value": artist}},
    }
    return {"query": {"pages": {"1": {"imageinfo": [info]}}}}  # fmt: skip


SUMMARY_BODY = {
    "type": "standard",
    "extract": "Amber Fort is a fort located in Amer, Rajasthan, India.",
    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Amber_Fort"}},
}


class MemoryCache:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        self.store[key] = value


def about(cache: Cache | None = None) -> About | None:
    async def go() -> About | None:
        async with make_http_client(SETTINGS) as client:
            source = WikiSource(client=client, cache=cache or NoCache(), settings=SETTINGS)
            return await source.about(QID)

    return asyncio.run(go())


@respx.mock
def test_a_photo_under_an_allowed_licence_is_kept_with_its_credit() -> None:
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons("CC BY-SA 4.0"))
    found = about()
    assert found is not None and found.photo is not None
    assert (found.photo.url, found.photo.file_page) == (THUMB, FILE_PAGE)
    assert (found.photo.author, found.photo.licence) == ("Ravi K", "CC BY-SA 4.0")
    assert found.photo.source.type == "wikimedia_commons"
    assert found.photo.source.attribution == "Ravi K · CC BY-SA 4.0"
    assert found.description is not None
    assert found.description.text == SUMMARY_BODY["extract"]
    assert found.description.source.type == "wikipedia"
    assert found.description.source.licence == "CC BY-SA 4.0"
    assert found.description.source.attribution == "Excerpt from Wikipedia"


@respx.mock
@pytest.mark.parametrize("licence", ["CC BY-NC 4.0", "CC BY-ND 2.0", "GFDL", ""])
def test_a_photo_under_any_other_licence_is_never_kept(licence: str) -> None:
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons(licence))
    found = about()
    assert found is not None and found.photo is None
    assert found.description is not None  # the text is still fine


@respx.mock
def test_a_thumbnail_on_the_new_host_is_kept_at_the_upload_host() -> None:
    # Commons now answers thumbnails on thumb.wikimedia.org, with tracking parameters.
    moved = (
        THUMB.replace("upload.wikimedia.org", "thumb.wikimedia.org")
        + "?utm_source=x&utm_content=thumbnail"
    )
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons("CC BY-SA 4.0", thumb=moved))
    found = about()
    assert found is not None and found.photo is not None
    assert found.photo.url == THUMB  # the host the web app's CSP allows, nothing appended


@respx.mock
def test_a_photo_on_any_other_host_is_not_kept() -> None:
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons("CC BY-SA 4.0", thumb="https://example.com/Amber.jpg"))
    found = about()
    assert found is not None and found.photo is None


@respx.mock
def test_a_photo_with_no_author_to_credit_is_not_kept() -> None:
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons("CC BY 4.0", artist="  "))
    found = about()
    assert found is not None and found.photo is None


@respx.mock
def test_a_montage_crediting_its_own_file_page_is_not_kept() -> None:
    """Jaipur's city montage credits "see above. Compilation: …": no one, on our page."""
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(
        json=commons("CC BY-SA 4.0", artist="see above. Compilation: Someone")
    )
    found = about()
    assert found is not None and found.photo is None and found.description is not None


@respx.mock
def test_without_a_wikipedia_article_the_wikidata_description_is_used() -> None:
    respx.get(WIKIDATA).respond(json=entity(title=None, image=None))
    found = about()
    assert found is not None and found.photo is None and found.description is not None
    assert found.description.text == "fort in Rajasthan, India"
    assert found.description.source.type == "wikidata"
    assert found.description.source.licence == "CC0-1.0"


@respx.mock
def test_a_failure_gives_nothing_and_never_raises() -> None:
    respx.get(WIKIDATA).respond(status_code=503)
    assert about() is None


@respx.mock
def test_a_complete_answer_is_kept() -> None:
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(json=SUMMARY_BODY)
    respx.get(COMMONS).respond(json=commons("CC BY-SA 4.0"))
    cache = MemoryCache()
    assert about(cache) is not None
    assert len(cache.store) == 1


@respx.mock
def test_an_answer_that_lost_a_part_is_used_once_and_not_kept() -> None:
    """A Wikidata line in place of a summary that failed must not stay for 30 days."""
    respx.get(WIKIDATA).respond(json=entity())
    respx.get(SUMMARY + "Amber_Fort").respond(status_code=503)
    respx.get(COMMONS).respond(json=commons("CC BY-SA 4.0"))
    cache = MemoryCache()
    found = about(cache)
    assert found is not None and found.photo is not None
    assert found.description is not None and found.description.source.type == "wikidata"
    assert cache.store == {}


@respx.mock
def test_after_a_429_wikimedia_is_not_asked_again_for_a_minute() -> None:
    """ADR 0069: no retry at once (Wikimedia asks for 5 s or more), and nothing sent
    while its per-minute limit is spent; the stops go without, and are not cached."""
    route = respx.get(WIKIDATA).mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json=entity(title=None, image=None))]
    )
    now = [1000.0]
    cache = MemoryCache()

    async def go() -> tuple[About | None, About | None, int, About | None]:
        async with make_http_client(SETTINGS) as client:
            source = WikiSource(client=client, cache=cache, settings=SETTINGS, clock=lambda: now[0])
            first = await source.about(QID)
            now[0] += PAUSE_S - 1
            second = await source.about("Q42")
            calls = route.call_count
            now[0] += 1
            third = await source.about(QID)
            return first, second, calls, third

    first, second, calls_in_pause, third = asyncio.run(go())
    assert first is None and second is None
    assert calls_in_pause == 1  # the 429 itself, not retried; nothing during the pause
    assert third is not None and third.description is not None
    assert route.call_count == 2
    assert len(cache.store) == 1  # only the answer after the pause


def test_requests_stay_within_wikimedias_published_limits() -> None:
    # 200 a minute for an identified client, and below 5 a second (ADR 0069).
    assert 60 / MIN_INTERVAL_S <= 200
    assert 1 / MIN_INTERVAL_S < 5
    assert PAUSE_S >= 60


def test_a_malformed_id_is_not_requested() -> None:
    async def go() -> About | None:
        async with make_http_client(SETTINGS) as client:
            source = WikiSource(client=client, cache=NoCache(), settings=SETTINGS)
            return await source.about("Q1 OR 1=1")

    assert asyncio.run(go()) is None


def test_a_stored_photo_must_carry_an_allowlisted_licence() -> None:
    """Defence in depth: the version itself refuses any other licence (DATA-11)."""
    from pydantic import ValidationError

    from app.core.provenance import SourceRef
    from app.modules.itinerary.schemas import Photo

    def photo(licence: str) -> Photo:
        source = SourceRef(type="wikimedia_commons", name="Wikimedia Commons", status="verified",
                           licence=licence)  # fmt: skip
        return Photo(
            url=THUMB, file_page=FILE_PAGE, author="Ravi K", licence=licence, source=source
        )

    assert photo("CC BY 4.0").licence == "CC BY 4.0"
    with pytest.raises(ValidationError):
        photo("CC BY-NC 4.0")


def fame_of(qids: list[str]) -> dict[str, int]:
    async def go() -> dict[str, int]:
        async with make_http_client(SETTINGS) as client:
            return await WikiSource(client=client, cache=NoCache(), settings=SETTINGS).fame(qids)

    return asyncio.run(go())


@respx.mock
def test_fame_counts_languages_in_batches() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        ids = request.url.params["titles"].split("|")
        assert len(ids) <= 50
        pages = {q: {"title": q, "pageprops": {"wb-sitelinks": q[1:]}} for q in ids if q != "Q7"}
        return httpx.Response(200, json={"query": {"pages": {**pages, "-1": {"title": "Q7"}}}})

    route = respx.get("https://www.wikidata.org/w/api.php").mock(side_effect=answer)
    qids = [f"Q{n}" for n in range(1, 61)]
    found = fame_of([*qids, "not-an-id"])
    assert route.call_count == 2
    assert found["Q60"] == 60 and "Q7" not in found and len(found) == 59


@respx.mock
def test_fame_unknown_when_wikidata_fails() -> None:
    respx.get("https://www.wikidata.org/w/api.php").respond(429)
    assert fame_of(["Q1"]) == {}
