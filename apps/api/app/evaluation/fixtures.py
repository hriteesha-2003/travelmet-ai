"""Recorded API answers for the quality suite (§19.4 step 1, T-402).

The quality suite runs the real model on recorded data, so runs differ only by what
the model does. `--record` runs against the live services and keeps every answer in
eval/fixtures/<destination>.json, with the time it was recorded. Every later run
replays those answers, and its clock is set back to that time, so the trips get the
same dates and ask the same questions.

In replay, a question the recording doesn't hold is an error (`FixtureMissing`), with
one exception: routes. The day's final order is the model's choice, so its route can
be new. A route is then asked live, if the run allows it, and kept; otherwise the
labelled straight-line estimate is used, as when OSRM is down. Every live call is
counted per provider, success or not: the "external API success rate" (§19.3).
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.integrations.base import Unavailable
from app.integrations.fx import FxRate
from app.integrations.places import PlacesResult
from app.integrations.routing import Matrix, Point, Route, fallback_route
from app.integrations.weather import WeatherResult
from app.planning.deps import Places, Rates, Routing, WeatherSource

NOT_RECORDED = "route_not_recorded"  # a straight-line route's reason, in replay


class FixtureMissing(Exception):
    """Replay asked a question the recording doesn't hold: record again."""


@dataclass
class Fixture:
    path: Path
    recorded_at: datetime
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)  # kind → key → answer
    changed: bool = False

    @staticmethod
    def load(path: Path) -> Fixture:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Fixture(path, datetime.fromisoformat(raw["recorded_at"]), raw["answers"])

    @staticmethod
    def new(path: Path, now: datetime) -> Fixture:
        return Fixture(path, now.astimezone(UTC).replace(microsecond=0), changed=True)

    def save(self) -> None:
        if not self.changed:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"recorded_at": self.recorded_at.isoformat(), "answers": self.answers}
        self.path.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        self.changed = False

    def get(self, kind: str, key: str) -> dict[str, Any] | None:
        return self.answers.get(kind, {}).get(key)

    def put(self, kind: str, key: str, answer: dict[str, Any]) -> None:
        self.answers.setdefault(kind, {})[key] = answer
        self.changed = True


def key(**args: Any) -> str:
    """One question, as text: the same arguments always give the same key."""
    return json.dumps(args, sort_keys=True, default=_plain)


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"can't key {type(value).__name__}")


def _encode(value: BaseModel | Unavailable) -> dict[str, Any]:
    if isinstance(value, Unavailable):
        return {"unavailable": asdict(value)}
    return {"value": value.model_dump(mode="json")}


def _decode[M: BaseModel](answer: dict[str, Any], model: type[M]) -> M | Unavailable:
    if "unavailable" in answer:
        return Unavailable(**answer["unavailable"])
    return model.model_validate(answer["value"])


@dataclass
class ApiCalls:
    """Live calls per provider: (attempts, successes)."""

    attempts: Counter[str] = field(default_factory=Counter)
    successes: Counter[str] = field(default_factory=Counter)

    def count(self, provider: str, ok: bool) -> None:
        self.attempts[provider] += 1
        self.successes[provider] += ok


class _Recorded:
    def __init__(self, fixture: Fixture, calls: ApiCalls) -> None:
        self.fixture, self.calls = fixture, calls

    def _missing(self, kind: str, question: str) -> FixtureMissing:
        return FixtureMissing(f"{self.fixture.path.name} has no {kind} answer for {question}")


class RecordedPlaces(_Recorded):
    def __init__(self, fixture: Fixture, calls: ApiCalls, live: Places | None) -> None:
        super().__init__(fixture, calls)
        self.live = live

    async def around(
        self, lat: float, lon: float, *, radius_m: int | None = None
    ) -> PlacesResult | Unavailable:
        question = key(lat=round(lat, 4), lon=round(lon, 4), radius_m=radius_m)
        if self.live is None:
            answer = self.fixture.get("places", question)
            if answer is None:
                raise self._missing("places", question)
            return _decode(answer, PlacesResult)
        result = await self.live.around(lat, lon, radius_m=radius_m)
        self.calls.count("overpass", isinstance(result, PlacesResult))
        self.fixture.put("places", question, _encode(result))
        return result


class RecordedWeather(_Recorded):
    def __init__(self, fixture: Fixture, calls: ApiCalls, live: WeatherSource | None) -> None:
        super().__init__(fixture, calls)
        self.live = live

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
        question = key(lat=round(lat, 4), lon=round(lon, 4), tz=tz, start=start, end=end)
        if self.live is None:
            answer = self.fixture.get("weather", question)
            if answer is None:
                raise self._missing("weather", question)
            return WeatherResult.model_validate(answer["value"])
        result = await self.live.for_dates(lat, lon, tz=tz, start=start, end=end, now=now)
        self.calls.count("open-meteo", any(d.value is not None for d in result.days))
        self.fixture.put("weather", question, _encode(result))
        return result


class RecordedRates(_Recorded):
    def __init__(self, fixture: Fixture, calls: ApiCalls, live: Rates | None) -> None:
        super().__init__(fixture, calls)
        self.live = live

    async def rate(self, base: str, quote: str) -> FxRate | Unavailable:
        question = key(base=base, quote=quote)
        if self.live is None:
            answer = self.fixture.get("rates", question)
            if answer is None:
                raise self._missing("rates", question)
            return _decode(answer, FxRate)
        result = await self.live.rate(base, quote)
        if base != quote:
            self.calls.count("frankfurter", isinstance(result, FxRate))
        self.fixture.put("rates", question, _encode(result))
        return result


class RecordedRouting(_Recorded):
    """Tables are recorded; a new route goes live when `live` is given (and is kept)."""

    def __init__(
        self, fixture: Fixture, calls: ApiCalls, live: Routing | None, *, recording: bool
    ) -> None:
        super().__init__(fixture, calls)
        self.live, self.recording = live, recording

    async def matrix(self, points: list[Point]) -> Matrix:
        question = key(points=points)
        answer = self.fixture.get("matrix", question)
        if answer is not None and not self.recording:
            return Matrix.model_validate(answer["value"])
        if self.live is None or not self.recording:
            raise self._missing("route table", f"{len(points)} points")
        result = await self.live.matrix(points)
        self.calls.count("osrm", not result.approximate)
        self.fixture.put("matrix", question, _encode(result))
        return result

    async def route(self, points: list[Point]) -> Route:
        question = key(points=points)
        answer = self.fixture.get("route", question)
        if answer is not None and not self.recording:
            return Route.model_validate(answer["value"])
        if self.live is None:
            return fallback_route(points, NOT_RECORDED)
        result = await self.live.route(points)
        self.calls.count("osrm", not result.approximate)
        self.fixture.put("route", question, _encode(result))
        return result
