"""T-207 check: descriptions from Wikidata and Wikipedia, photos from Commons with a
licence allowlist; a non-allowlisted image is never shown (DATA-03, DATA-11, §8.9).

HTTP is mocked with respx. The answers are hand-made in each API's JSON shape, not
recorded data.
"""

import asyncio
from typing import Any

import pytest
import respx

from app.core.config import Settings
from app.core.licences import allowed_licence
from app.integrations.base import make_http_client
from app.integrations.cache import NoCache
from app.integrations.wiki import COMMONS, SUMMARY, WIKIDATA, About, WikiSource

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


def about() -> About | None:
    async def go() -> About | None:
        async with make_http_client(SETTINGS) as client:
            return await WikiSource(client=client, cache=NoCache(), settings=SETTINGS).about(QID)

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
