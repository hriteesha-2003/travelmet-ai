"""Share links and exports (ITIN-07, ITIN-08, S13, T-408).

A link shows the trip's approved plan, read-only, to anyone who has it: always the plan
approved now, so a later approval shows up and stopping sharing ends it at once. What a
stranger sees is built field by field (`SharedPlan`), never by removing fields.
"""

import re
import secrets
from datetime import datetime

from app.core.db import Document
from app.core.errors import AppError
from app.core.ownership import not_found
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.itinerary.repository import VersionRepository
from app.modules.itinerary.schemas import VersionRead
from app.modules.itinerary.service import get_version
from app.modules.sharing.ics import calendar, filename
from app.modules.sharing.repository import ShareRepository
from app.modules.sharing.schemas import (
    TOKEN_BYTES,
    TOKEN_PATTERN,
    SharedCost,
    SharedPlan,
    ShareLink,
)
from app.modules.trips.repository import TripRepository
from app.modules.trips.service import to_trip

UNSHARED = {"note": None, "pinned": False}

GONE = AppError(
    404,
    "share_not_found",
    "This link doesn't work. Its owner may have stopped sharing the trip.",
)


async def share(
    trips: TripRepository,
    shares: ShareRepository,
    *,
    user_id: str,
    role: Role,
    trip_id: str,
    now: datetime,
) -> ShareLink:
    """The trip's link, made on the first ask. 409 `nothing_to_share` before any plan
    is approved."""
    ensure_can_write(role)
    trip = await _owned(trips, user_id=user_id, trip_id=trip_id)
    if not trip.get("approved_version_id"):
        raise AppError(409, "nothing_to_share", "Approve a plan before you share the trip.")
    existing = await shares.get_for(user_id=user_id, trip_id=trip_id)
    doc = existing or await shares.create(
        user_id=user_id, trip_id=trip_id, token=secrets.token_urlsafe(TOKEN_BYTES), now=now
    )
    return _link(doc)


async def link(
    trips: TripRepository, shares: ShareRepository, *, user_id: str, trip_id: str
) -> ShareLink:
    await _owned(trips, user_id=user_id, trip_id=trip_id)
    return _link(await shares.get_for(user_id=user_id, trip_id=trip_id))


async def stop_sharing(
    trips: TripRepository, shares: ShareRepository, *, user_id: str, role: Role, trip_id: str
) -> None:
    """The link stops working at once. Doing it twice is fine."""
    ensure_can_write(role)
    await _owned(trips, user_id=user_id, trip_id=trip_id)
    await shares.delete_for(user_id=user_id, trip_id=trip_id)


async def shared_plan(
    shares: ShareRepository,
    trips: TripRepository,
    versions: VersionRepository,
    *,
    token: str,
    now: datetime,
) -> SharedPlan:
    """What a link shows. Any link that doesn't lead to an approved plan, for whatever
    reason, answers the same 404, so a stranger learns nothing from trying."""
    share = await shares.find_token(token) if re.fullmatch(TOKEN_PATTERN, token) else None
    if share is None:
        raise GONE
    owner = share["user_id"]
    trip_doc = await trips.get(user_id=owner, trip_id=share["trip_id"])
    version_id = trip_doc.get("approved_version_id") if trip_doc else None
    version_doc = await versions.get(user_id=owner, version_id=version_id) if version_id else None
    if trip_doc is None or version_doc is None:
        raise GONE
    trip = to_trip(trip_doc, now.date())
    fields = {key: value for key, value in version_doc.items() if key != "_id"}
    version = VersionRead.model_validate({**fields, "id": str(version_doc["_id"])})
    budget = version.budget
    return SharedPlan(
        destination=trip.destination,
        start_date=trip.start_date,
        end_date=trip.end_date,
        days=trip.days,
        travellers=trip.travellers,
        fx=version.fx,
        # A stop's note is the traveller's own, and its pin is how they plan: neither is
        # part of what they share.
        plan=[
            day.model_copy(
                update={"slots": [stop.model_copy(update=UNSHARED) for stop in day.slots]}
            )
            for day in version.days
        ],
        cost=SharedCost(
            typical_minor=budget.typical_minor,
            low_minor=budget.low_minor,
            high_minor=budget.high_minor,
            currency=budget.currency,
            per_person_minor=budget.per_person_minor,
            unknown_items=budget.unknown_items,
            lines=budget.lines,
        )
        if budget
        else None,
        shared_at=share["created_at"],
    )


async def export_ics(
    trips: TripRepository,
    versions: VersionRepository,
    *,
    user_id: str,
    version_id: str,
    now: datetime,
) -> tuple[str, str]:
    """A version of your plan as a calendar file: (file name, contents)."""
    version = await get_version(versions, user_id=user_id, version_id=version_id)
    trip = to_trip(await _owned(trips, user_id=user_id, trip_id=version.trip_id), now.date())
    return filename(trip), calendar(trip, version, now=now)


async def _owned(trips: TripRepository, *, user_id: str, trip_id: str) -> Document:
    trip = await trips.get(user_id=user_id, trip_id=trip_id)
    if trip is None:
        raise not_found("trip")
    return trip


def _link(doc: Document | None) -> ShareLink:
    if doc is None:
        return ShareLink(token=None, created_at=None)
    return ShareLink(token=doc["token"], created_at=doc["created_at"])
