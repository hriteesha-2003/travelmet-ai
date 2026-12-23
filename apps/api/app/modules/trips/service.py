"""Trip rules: create, list and read (TRIP-01–04, §11.2).

The checks here are the ones a schema can't make: the destination must resolve to a
time zone (TRIP-03), and the start date must fall between today and +18 months in
the destination's own time zone (TRIP-02). Failures use the same 422
`validation_error` shape as schema errors, one entry per field.
"""

import base64
import binascii
import json
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bson import ObjectId

from app.core.db import Document
from app.core.errors import AppError
from app.core.ownership import not_found
from app.core.provenance import SourceRef
from app.integrations.geocoding import OSM_ATTRIBUTION, OSM_LICENCE
from app.integrations.places import OverpassPlaces
from app.integrations.timezones import TimeZoneLookup
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.destinations import coverage as coverage_tiers
from app.modules.destinations.repository import DestinationRepository
from app.modules.jobs.repository import JobRepository
from app.modules.trips.options import MAX_MONTHS_AHEAD
from app.modules.trips.repository import Group, PageKey, TripRepository
from app.modules.trips.schemas import Trip, TripCreate, TripPage

_OSM_TYPES = {"N": "node", "W": "way", "R": "relation"}


def field_error(loc: list[str], msg: str, type_: str) -> AppError:
    """A 422 in the same shape as Pydantic's, so the UI shows it beside the field."""
    return AppError(
        422,
        "validation_error",
        "Some fields are invalid.",
        details={"fields": [{"loc": loc, "msg": msg, "type": type_}]},
    )


def add_months(day: date, months: int) -> date:
    """Same day of the month, `months` later; clamped to the month's last day."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    next_month = date(year + month // 12, month % 12 + 1, 1)
    last_day = (next_month - timedelta(days=1)).day
    return date(year, month, min(day.day, last_day))


def start_date_window(now: datetime, tz: str) -> tuple[date, date]:
    """TRIP-02: from today to +18 months, in the destination's time zone."""
    today = now.astimezone(ZoneInfo(tz)).date()
    return today, add_months(today, MAX_MONTHS_AHEAD)


def _destination_source(osm_id: str | None) -> SourceRef:
    """The place came from Photon search (T-108); the client sends the picked result."""
    url = None
    if osm_id and osm_id[:1] in _OSM_TYPES and osm_id[1:].isdigit():
        url = f"https://www.openstreetmap.org/{_OSM_TYPES[osm_id[0]]}/{osm_id[1:]}"
    return SourceRef(
        type="api_live",
        name="Photon (OpenStreetMap data)",
        url=url,
        status="verified",
        licence=OSM_LICENCE,
        attribution=OSM_ATTRIBUTION,
    )


def _group_of(doc: Document, today: date) -> Group:
    if doc["end_date"] < today.isoformat():
        return "past"
    return "in_review" if doc["status"] == "in_review" else "upcoming"


def to_trip(doc: Document, today: date, active_job_id: str | None = None) -> Trip:
    fields = {k: v for k, v in doc.items() if k not in ("_id", "user_id")}
    return Trip(
        id=str(doc["_id"]), group=_group_of(doc, today), active_job_id=active_job_id, **fields
    )


async def create(
    repo: TripRepository,
    destinations: DestinationRepository,
    time_zones: TimeZoneLookup,
    places: OverpassPlaces,
    *,
    user_id: str,
    role: Role,
    body: TripCreate,
    now: datetime,
) -> Trip:
    ensure_can_write(role)  # the demo is read-only (§16.2)
    place = body.destination
    tz = await time_zones.at(lat=place.lat, lon=place.lon)
    if tz is None:
        raise field_error(
            ["body", "destination"],
            "We couldn't work out this place's time zone. Pick another search result.",
            "destination_unresolved",
        )

    earliest, latest = start_date_window(now, tz)
    if body.start_date < earliest:
        raise field_error(["body", "start_date"], "Pick today or a later date.", "date_in_past")
    if body.start_date > latest:
        raise field_error(
            ["body", "start_date"],
            f"Pick a date within {MAX_MONTHS_AHEAD} months.",
            "date_too_far",
        )

    # Cache only: the coverage endpoint already checked when the user picked the place,
    # and a busy Overpass must never hold up saving (§8.7). Missing → "unchecked".
    coverage = await coverage_tiers.assess(
        place.lat,
        place.lon,
        place.country_code,
        await destinations.curated_areas(),
        places,
        fetch=False,
    )
    end_date = body.start_date + timedelta(days=body.days - 1)
    doc: dict[str, Any] = {
        "user_id": user_id,
        "destination": {
            "slug": coverage.curated_slug,
            **place.model_dump(),
            "tz": tz,
            "tier": coverage.tier,
            "source": _destination_source(place.osm_id).model_dump(mode="json"),
        },
        **body.model_dump(mode="json", exclude={"destination"}),
        "end_date": end_date.isoformat(),
        "status": "draft",
        "current_version_id": None,
        "approved_version_id": None,
        "out_of_date": False,
        "created_at": now,
        "updated_at": now,
    }
    doc["_id"] = ObjectId(await repo.insert(doc))
    return to_trip(doc, now.date())


async def get(
    repo: TripRepository, jobs: JobRepository, *, user_id: str, trip_id: str, now: datetime
) -> Trip:
    doc = await repo.get(user_id=user_id, trip_id=trip_id)
    if doc is None:
        raise not_found("trip")
    active = await jobs.active_for_trips(user_id=user_id, trip_ids=[str(doc["_id"])])
    return to_trip(doc, now.date(), active.get(str(doc["_id"])))


# --- cursors: opaque to clients, {"s": start_date, "i": trip id} in base64url ----------


def encode_cursor(key: PageKey) -> str:
    raw = json.dumps({"s": key.start_date, "i": key.trip_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> PageKey:
    bad = field_error(
        ["query", "cursor"], "This page link is no longer valid. Reload the list.", "invalid_cursor"
    )
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        start, trip_id = data["s"], data["i"]
        date.fromisoformat(start)
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise bad from None
    if not isinstance(trip_id, str) or not ObjectId.is_valid(trip_id):
        raise bad
    return PageKey(start_date=start, trip_id=trip_id)


async def list_trips(
    repo: TripRepository,
    jobs: JobRepository,
    *,
    user_id: str,
    group: Group,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> TripPage:
    """TRIP-04. "Today" here is the UTC date: grouping is for display only."""
    today = now.date()
    after = decode_cursor(cursor) if cursor else None
    docs = await repo.list(user_id=user_id, group=group, today=today, after=after, limit=limit)
    page = docs[:limit]
    next_cursor = None
    if len(docs) > limit:
        last = page[-1]
        next_cursor = encode_cursor(
            PageKey(start_date=last["start_date"], trip_id=str(last["_id"]))
        )
    # One query for the page: each trip's job in progress, if any (§13.4).
    active = await jobs.active_for_trips(user_id=user_id, trip_ids=[str(d["_id"]) for d in page])
    items = [to_trip(d, today, active.get(str(d["_id"]))) for d in page]
    return TripPage(items=items, next_cursor=next_cursor)
