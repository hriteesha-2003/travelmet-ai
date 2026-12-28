"""A plan as a calendar file (ITIN-08, RFC 5545, T-408). No library: it is plain text.

One event per stop, at its start time on its day, in the destination's time zone,
written in UTC so every calendar places it the same way. A stop whose visit length
is unavailable gets no end time rather than an invented one. The traveller's own note
on a stop goes in its description: this file is theirs.
"""

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.itinerary.schemas import Activity, Day, VersionRead
from app.modules.trips.schemas import Trip

SLOT_NAME = {"morning": "Morning", "afternoon": "Afternoon", "evening": "Evening"}


def calendar(trip: Trip, version: VersionRead, *, now: datetime) -> str:
    zone = ZoneInfo(trip.destination.tz)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Travelmet AI//Trip plan//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_text(f'{trip.destination.name} trip')}",
    ]
    for day in version.days:
        for stop in day.slots:
            lines += _event(version.id, day, stop, zone, now)
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)


def filename(trip: Trip) -> str:
    """e.g. jaipur-2027-02-10.ics"""
    name = re.sub(
        r"[^a-z0-9]+", "-", (trip.destination.slug or trip.destination.name).lower()
    ).strip("-")
    return f"{name or 'trip'}-{trip.start_date.isoformat()}.ics"


def _event(version_id: str, day: Day, stop: Activity, zone: ZoneInfo, now: datetime) -> list[str]:
    hour, minute = (int(part) for part in stop.start.split(":"))
    start = datetime.combine(day.date, time(hour, minute), tzinfo=zone)
    name = stop.place.name.value or "A stop with no name"
    about = [f"Day {day.day} · {SLOT_NAME.get(stop.slot, stop.slot)}"]
    if stop.why.value:
        about.insert(0, stop.why.value)
    if stop.note:
        about.append(f"Your note: {stop.note}")
    event = [
        "BEGIN:VEVENT",
        f"UID:{version_id}-{stop.id}@travelmet",
        f"DTSTAMP:{_utc(now)}",
        f"DTSTART:{_utc(start)}",
    ]
    if stop.duration_min.value is not None:
        event.append(f"DTEND:{_utc(start + timedelta(minutes=stop.duration_min.value))}")
    event += [
        f"SUMMARY:{_text(name)}",
        f"LOCATION:{_text(name)}",
        f"GEO:{stop.place.lat:.6f};{stop.place.lon:.6f}",
        f"DESCRIPTION:{_text(chr(10).join(about))}",
    ]
    if stop.links:
        event.append(f"URL:{stop.links[0].url}")
    event.append("END:VEVENT")
    return event


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _text(value: str) -> str:
    """RFC 5545 TEXT: backslashes, semicolons and commas escaped, newlines as \\n."""
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"\r\n|\r|\n", "\\\\n", value)


def _fold(line: str) -> str:
    """Lines longer than 75 octets go on in lines that start with a space (§3.1),
    never splitting a character's UTF-8 bytes."""
    out: list[str] = []
    current, size = "", 0
    for char in line:
        width = len(char.encode())
        if size + width > (75 if not out else 74):
            out.append(current)
            current, size = "", 0
        current += char
        size += width
    out.append(current)
    return "\r\n ".join(out)
