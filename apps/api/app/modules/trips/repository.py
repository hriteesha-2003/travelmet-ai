"""The only code that touches the `trips` collection (§11.1).

Every query takes `user_id` and filters on it (AUTH-04, app/core/ownership.py).
Dates are stored as "YYYY-MM-DD" strings, which sort and compare correctly and
don't pretend to carry a time or a time zone.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal

from bson import ObjectId
from fastapi import Depends
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument

from app.core.db import Database, DbDep, Document
from app.core.ownership import owned_filter, owner_filter

COLLECTION = "trips"

INDEXES = [
    IndexModel([("user_id", ASCENDING), ("start_date", ASCENDING)], name="user_start_date"),
    IndexModel([("user_id", ASCENDING), ("status", ASCENDING)], name="user_status"),
]

Group = Literal["upcoming", "in_review", "past"]


@dataclass(frozen=True)
class PageKey:
    """Where the previous page stopped: its last trip's start date and id."""

    start_date: str
    trip_id: str


def group_filter(group: Group, today: date) -> Document:
    """TRIP-04 groups. Past is by date alone; a trip still running today is not past."""
    today_s = today.isoformat()
    if group == "past":
        return {"end_date": {"$lt": today_s}}
    if group == "in_review":
        return {"end_date": {"$gte": today_s}, "status": "in_review"}
    return {"end_date": {"$gte": today_s}, "status": {"$ne": "in_review"}}


class TripRepository:
    def __init__(self, db: Database) -> None:
        self._trips = db[COLLECTION]

    async def insert(self, doc: Document) -> str:
        result = await self._trips.insert_one(doc)
        return str(result.inserted_id)

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        return await self._trips.find_one(query) if query else None

    async def set_status(
        self,
        *,
        user_id: str,
        trip_id: str,
        status: str,
        now: datetime,
        only_if: str | None = None,
    ) -> bool:
        """Move the trip along its state machine (§11.2). With `only_if`, change it only
        when it still has that status, so a late writer never undoes a newer change."""
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        if query is None:
            return False
        if only_if is not None:
            query["status"] = only_if
        result = await self._trips.update_one(
            query, {"$set": {"status": status, "updated_at": now}}
        )
        return result.modified_count == 1

    async def set_current_version(
        self, *, user_id: str, trip_id: str, version_id: str, now: datetime, fresh: bool = False
    ) -> bool:
        """Point the trip at its newest version (§11.3). Saving it again is harmless.
        `fresh`: the version was planned from the trip as it is, so it is no longer
        out of date (T-210)."""
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        if query is None:
            return False
        changes: Document = {"current_version_id": version_id, "updated_at": now}
        if fresh:
            changes["out_of_date"] = False
        result = await self._trips.update_one(query, {"$set": changes})
        return result.matched_count == 1

    async def update(
        self, *, user_id: str, trip_id: str, changes: Document, now: datetime
    ) -> Document | None:
        """Change a trip's details (T-210) unless a plan is being made; the trip after,
        or None if it is gone or being planned."""
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        if query is None:
            return None
        return await self._trips.find_one_and_update(
            {**query, "status": {"$ne": "planning"}},
            {"$set": {**changes, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )

    async def set_review_outcome(
        self,
        *,
        user_id: str,
        trip_id: str,
        status: str,
        approved_version_id: str | None,
        now: datetime,
    ) -> bool:
        """After a review (§11.2): the trip's status and its approved version."""
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        if query is None:
            return False
        result = await self._trips.update_one(
            query,
            {
                "$set": {
                    "status": status,
                    "approved_version_id": approved_version_id,
                    "updated_at": now,
                }
            },
        )
        return result.matched_count == 1

    async def list(
        self, *, user_id: str, group: Group, today: date, after: PageKey | None, limit: int
    ) -> list[Document]:
        """One page, plus one extra document so the caller knows if there is more.

        Upcoming and in-review trips come soonest first; past trips latest first.
        """
        newest_first = group == "past"
        order = DESCENDING if newest_first else ASCENDING
        query: dict[str, Any] = {**owner_filter(user_id=user_id), **group_filter(group, today)}
        if after is not None:
            beyond = "$lt" if newest_first else "$gt"
            query["$or"] = [
                {"start_date": {beyond: after.start_date}},
                {"start_date": after.start_date, "_id": {beyond: ObjectId(after.trip_id)}},
            ]
        cursor = self._trips.find(query).sort([("start_date", order), ("_id", order)])
        return [doc async for doc in cursor.limit(limit + 1)]


def get_trip_repo(db: DbDep) -> TripRepository:
    return TripRepository(db)


TripRepoDep = Annotated[TripRepository, Depends(get_trip_repo)]
