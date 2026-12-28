"""ADR 0073: the landing page's cities come from the API, live, with no sign-in.

Each curated destination comes with its Wikipedia summary, its Commons photo (author
and licence included) and today's forecast where it is. A part that can't be fetched
is null, never invented.
"""

from datetime import UTC, date, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.clock import get_clock
from app.core.provenance import SourceRef
from app.integrations.weather import (
    DayWeather,
    Weather,
    WeatherResult,
    forecast_source,
    get_weather,
)
from app.integrations.weather import unavailable as no_weather
from app.integrations.wiki import About, Description, Photo, get_wiki
from app.modules.destinations.featured import local_date
from app.modules.destinations.repository import FeaturedArea, get_destination_repo

# 20:30 UTC on 2 January is already 3 January in Kolkata and in Singapore.
NOW = datetime(2027, 1, 2, 20, 30, tzinfo=UTC)
KOLKATA = FeaturedArea("kolkata", "Kolkata", "India", 22.5726, 88.3639, "Asia/Kolkata", "Q1348")
SINGAPORE = FeaturedArea(
    "singapore", "Singapore", "Singapore", 1.29, 103.852, "Asia/Singapore", None
)

WIKIPEDIA = SourceRef(type="wikipedia", name="Wikipedia", status="verified", licence="CC BY-SA 4.0")
COMMONS = SourceRef(
    type="wikimedia_commons", name="Wikimedia Commons", status="verified", licence="CC BY-SA 4.0"
)
ABOUT = About(
    description=Description(text="Kolkata is the capital of West Bengal.", source=WIKIPEDIA),
    photo=Photo(
        url="https://upload.wikimedia.org/thumb/kolkata.jpg",
        file_page="https://commons.wikimedia.org/wiki/File:Kolkata.jpg",
        author="A. Photographer",
        licence="CC BY-SA 4.0",
        source=COMMONS,
    ),
)


class FakeRepo:
    async def featured(self) -> list[FeaturedArea]:
        return [KOLKATA, SINGAPORE]


class FakeWiki:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def fame(self, qids: list[str]) -> dict[str, int]:
        return {}

    async def about(self, qid: str) -> About | None:
        self.asked.append(qid)
        return ABOUT if qid == "Q1348" else None


class FakeWeather:
    def __init__(self) -> None:
        self.asked: list[tuple[float, date]] = []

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
        self.asked.append((lat, start))
        if lat == SINGAPORE.lat:
            return WeatherResult(days=[no_weather(start, "provider_timeout")])
        value = Weather(
            t_max_c=27.5,
            t_min_c=15.0,
            rain_prob=10,
            precipitation_mm=0.0,
            code=1,
            summary="Mainly clear",
        )
        source = forecast_source("https://api.open-meteo.com/v1/forecast", NOW)
        return WeatherResult(days=[DayWeather(date=start, value=value, source=source)])


def client(app: FastAPI, wiki: FakeWiki, weather: FakeWeather) -> TestClient:
    app.dependency_overrides[get_destination_repo] = lambda: FakeRepo()
    app.dependency_overrides[get_wiki] = lambda: wiki
    app.dependency_overrides[get_weather] = lambda: weather
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    return TestClient(app)


def test_the_landing_page_cities_need_no_sign_in(app: FastAPI) -> None:
    wiki, weather = FakeWiki(), FakeWeather()
    response = client(app, wiki, weather).get("/api/v1/destinations/featured")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=600"
    kolkata, singapore = response.json()
    assert (kolkata["slug"], kolkata["name"], kolkata["country"]) == ("kolkata", "Kolkata", "India")
    assert kolkata["description"]["text"] == "Kolkata is the capital of West Bengal."
    assert kolkata["photo"]["author"] == "A. Photographer"
    assert kolkata["photo"]["licence"] == "CC BY-SA 4.0"
    assert kolkata["weather"]["t_max_c"] == 27.5
    assert kolkata["weather"]["summary"] == "Mainly clear"
    assert kolkata["weather"]["source"]["status"] == "forecast"
    assert kolkata["weather"]["date"] == "2027-01-03"  # the city's own today
    assert wiki.asked == ["Q1348"]  # no Wikidata item, no request


def test_what_could_not_be_fetched_is_null(app: FastAPI) -> None:
    singapore = (
        client(app, FakeWiki(), FakeWeather()).get("/api/v1/destinations/featured").json()[1]
    )
    assert singapore["description"] is None
    assert singapore["photo"] is None
    assert singapore["weather"] is None


def test_today_is_the_destinations_own() -> None:
    assert local_date(NOW, "Asia/Kolkata") == date(2027, 1, 3)
    assert local_date(NOW, "America/New_York") == date(2027, 1, 2)
    assert local_date(NOW, None) == date(2027, 1, 2)
    assert local_date(NOW, "Not/AZone") == date(2027, 1, 2)
