"""OSM `opening_hours`, the common subset (§10.4 "when parsed", T-124). No dependency.

Read: "24/7"; rules split by ";", each an optional weekday selector (Mo, Tu-Fr,
Sa,Su, Fr-Mo) and time ranges ("09:30-17:00,18:00-21:00") or "off"/"closed". A later
rule replaces an earlier one for the days it names; days no rule names are closed
(OSM's meaning). PH and SH (holidays) are ignored, as we don't know the holidays.

Anything else (months, dates, "sunrise", open ends, comments, a weekday selector with
no times) makes the whole value unknown: the critic then says "hours not verified"
rather than guessing (§10.4).
"""

import re
from dataclasses import dataclass

WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
HOLIDAYS = ("PH", "SH")

Interval = tuple[int, int]  # minutes from midnight; the end may be 1440

_DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH)"
_TIME = r"\d{1,2}:\d{2}-\d{1,2}:\d{2}"
_RULE = re.compile(
    rf"^(?P<days>{_DAY}(?:-{_DAY})?(?:,{_DAY}(?:-{_DAY})?)*)?\s*"
    rf"(?P<times>off|closed|{_TIME}(?:\s*,\s*{_TIME})*)?$"
)


@dataclass(frozen=True)
class Hours:
    week: tuple[tuple[Interval, ...], ...]  # Monday first; () is closed

    def on(self, weekday: int) -> tuple[Interval, ...]:
        return self.week[weekday]

    def fits(self, weekday: int, start: int, end: int) -> bool:
        return any(a <= start and end <= b for a, b in self.on(weekday))


def parse_hours(text: str | None) -> Hours | None:
    """The week's opening intervals, or None when the value can't be read."""
    if not text or not text.strip():
        return None
    if text.strip() == "24/7":
        return Hours((((0, 1440),),) * 7)
    week: list[tuple[Interval, ...] | None] = [None] * 7
    for part in text.split(";"):
        rule = part.strip()
        if not rule:
            continue
        parsed = _rule(rule)
        if parsed is None:
            return None
        days, intervals = parsed
        for day in days:
            week[day] = intervals
    if all(w is None for w in week):
        return None
    return Hours(tuple(w if w is not None else () for w in week))


def _rule(rule: str) -> tuple[list[int], tuple[Interval, ...]] | None:
    match = _RULE.match(rule)
    if not match or not match["times"]:
        return None  # unreadable, or days with no times
    days = _days(match["days"]) if match["days"] else list(range(7))
    if match["times"] in ("off", "closed"):
        return days, ()
    intervals = []
    for span in re.split(r"\s*,\s*", match["times"]):
        start, end = (_minutes(t) for t in span.split("-"))
        if start is None or end is None:
            return None
        intervals.append((start, end if end > start else 1440))  # past midnight: to 24:00
    return days, tuple(sorted(intervals))


def _days(selector: str) -> list[int]:
    days: list[int] = []
    for item in selector.split(","):
        first, _, last = item.partition("-")
        if first in HOLIDAYS or last in HOLIDAYS:
            continue
        a = WEEKDAYS.index(first)
        b = WEEKDAYS.index(last) if last else a
        days += [(a + n) % 7 for n in range((b - a) % 7 + 1)]  # Fr-Mo wraps the week
    return days


def _minutes(clock: str) -> int | None:
    hours, minutes = (int(x) for x in clock.split(":"))
    if hours > 24 or minutes > 59 or (hours == 24 and minutes):
        return None
    return hours * 60 + minutes
