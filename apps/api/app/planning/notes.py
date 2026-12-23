"""Practical day notes from data, by template (ITIN-10, §11.4, T-125). Never the LLM.

Each note is a `Fact[str]` with a `derived` source whose inputs are the values it was
calculated from, so the screen can show where it came from (ITIN-11):

- walking: the day's walked legs added up, "About 3 km of walking today";
- rain: the forecast's chance, or for a historical day the share of past years with
  rain on that date (app/integrations/weather.py), when it is at least 40%;
- early start: a first stop before 09:00;
- estimates: a day with a leg whose distance is a straight-line estimate.
"""

from app.core.provenance import Fact, SourceRef
from app.integrations.routing import Leg
from app.integrations.weather import DayWeather
from app.planning.rules import EARLY_START_BEFORE, RAIN_NOTE_PCT, WALK_NOTE_MIN_KM

TEMPLATE = "Travelmet day-note template"


def day_notes(
    starts: list[str],
    legs: list[Leg],
    approximate: bool,
    weather: DayWeather | None,
) -> list[Fact[str]]:
    """`starts` in time order; `legs` between consecutive stops."""
    notes = []
    walked = [leg for leg in legs if leg.mode == "walk"]
    km = sum(leg.km.value for leg in walked)
    if km >= WALK_NOTE_MIN_KM:
        notes.append(_note(f"About {_km(km)} km of walking today", _distinct(walked)))
    if weather is not None and weather.value is not None:
        chance = weather.value.rain_prob
        if chance is not None and chance >= RAIN_NOTE_PCT:
            text = (
                f"Rain is likely: a {chance}% chance in the forecast"
                if weather.source.status == "forecast"
                else f"It rained on this date in {chance}% of recent years"
            )
            notes.append(_note(text, [weather.source]))
    if starts and starts[0] < EARLY_START_BEFORE:
        notes.append(_note(f"Early start: the first stop is at {starts[0]}", []))
    if approximate:
        estimates = [leg.km.source for leg in legs if leg.km.source.type == "derived"]
        text = "Some travel times today are estimates: no road route was available"
        notes.append(_note(text, _unique(estimates)))
    return notes


def _note(text: str, inputs: list[SourceRef]) -> Fact[str]:
    source = SourceRef(type="derived", name=TEMPLATE, status="estimated", inputs=inputs)
    return Fact[str](value=text, source=source)


def _km(km: float) -> str:
    """To the nearest half kilometre, as people say it: "3", "2.5"."""
    halves = round(km * 2) / 2
    return f"{halves:g}"


def _distinct(legs: list[Leg]) -> list[SourceRef]:
    return _unique([leg.km.source for leg in legs])


def _unique(sources: list[SourceRef]) -> list[SourceRef]:
    kept: list[SourceRef] = []
    for source in sources:
        if source not in kept:
            kept.append(source)
    return kept
