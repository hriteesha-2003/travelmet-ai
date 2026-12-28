"""The landing page's cities, live (DISC-02, ADR 0073): the curated destinations, each
with its Wikipedia summary and Commons photo, and today's forecast where it is.

Every part comes through an adapter that caches it (Wikimedia for 30 days, Open-Meteo
by its own rules), so the page costs the providers little. A part that can't be fetched
is null: the card then shows the bundled photo, or no weather, and says nothing false.
"""

import asyncio
from datetime import date, datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError

from app.integrations.weather import WeatherResult
from app.integrations.wiki import About
from app.modules.destinations.repository import FeaturedArea
from app.modules.destinations.schemas import FeaturedDestination, TodaysWeather
from app.modules.itinerary.schemas import Description, Photo


class Areas(Protocol):
    async def featured(self) -> list[FeaturedArea]: ...


class Wiki(Protocol):
    async def about(self, qid: str) -> About | None: ...


class WeatherSource(Protocol):
    async def for_dates(
        self,
        lat: float,
        lon: float,
        *,
        tz: str | None,
        start: date,
        end: date,
        now: datetime | None = None,
    ) -> WeatherResult: ...


def local_date(now: datetime, time_zone: str | None) -> date:
    """Today in the destination's calendar (§9.4), or in UTC when it has none."""
    try:
        return now.astimezone(ZoneInfo(time_zone)).date() if time_zone else now.date()
    except (KeyError, ValueError):
        return now.date()


async def _weather(
    weather: WeatherSource, area: FeaturedArea, now: datetime
) -> TodaysWeather | None:
    today = local_date(now, area.time_zone)
    result = await weather.for_dates(
        area.lat, area.lon, tz=area.time_zone, start=today, end=today, now=now
    )
    day = next((d for d in result.days if d.date == today), None)
    if day is None or day.value is None:
        return None
    value = day.value
    return TodaysWeather(
        date=day.date,
        t_max_c=value.t_max_c,
        t_min_c=value.t_min_c,
        rain_prob=value.rain_prob,
        summary=value.summary,
        source=day.source,
    )


async def _about(wiki: Wiki, area: FeaturedArea) -> About | None:
    return await wiki.about(area.wikidata) if area.wikidata else None


def _public[M: BaseModel](model: type[M], value: BaseModel | None) -> M | None:
    """The adapter's answer as the public model, which checks the photo's licence and
    host again (DATA-11); one that doesn't pass is left out, not shown."""
    if value is None:
        return None
    try:
        return model.model_validate(value.model_dump())
    except ValidationError:
        return None


async def featured(
    areas: Areas, wiki: Wiki, weather: WeatherSource, *, now: datetime
) -> list[FeaturedDestination]:
    found = await areas.featured()
    abouts = await asyncio.gather(*(_about(wiki, a) for a in found))
    days = await asyncio.gather(*(_weather(weather, a, now) for a in found))
    return [
        FeaturedDestination(
            slug=area.slug,
            name=area.name,
            country=area.country,
            description=_public(Description, about.description) if about else None,
            photo=_public(Photo, about.photo) if about else None,
            weather=day,
        )
        for area, about, day in zip(found, abouts, days, strict=True)
    ]
