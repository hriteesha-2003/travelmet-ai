"""Trips against a real MongoDB: grouping, ordering, cursor paging, ownership (TRIP-04).

Trip documents are test fixtures written straight to the collection, so each group
and status can be set up exactly.
"""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.modules.jobs.repository import JobRepository
from app.modules.trips import repository
from app.modules.trips.repository import TripRepository
from app.modules.trips.service import list_trips

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
TODAY = NOW.date()


def trip(user_id: str, start: date, days: int = 3, status: str = "draft") -> dict[str, Any]:
    return {
        "user_id": user_id,
        "destination": {
            "slug": None,
            "name": f"Trip {start}",
            "region": None,
            "country": "India",
            "country_code": "IN",
            "lat": 22.57,
            "lon": 88.36,
            "osm_id": None,
            "tz": "Asia/Kolkata",
            "tier": "unchecked",
            "source": {"type": "api_live", "name": "Photon", "status": "verified"},
        },
        "origin": None,
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=days - 1)).isoformat(),
        "days": days,
        "travellers": 2,
        "budget": {"amount_minor": 100_000, "currency": "INR"},
        "style": "cultural",
        "interests": ["history"],
        "pace": "balanced",
        "stay_tier": "budget",
        "transport": "mixed",
        "notes": None,
        "status": status,
        "current_version_id": None,
        "approved_version_id": None,
        "out_of_date": False,
        "created_at": NOW,
        "updated_at": NOW,
    }


async def names(
    repo: TripRepository, jobs: JobRepository, user_id: str, group: Any, limit: int = 20
) -> tuple[list[str], list[str]]:
    """Every trip in a group, following cursors; also returns the page sizes seen."""
    seen: list[str] = []
    pages: list[str] = []
    cursor: str | None = None
    while True:
        page = await list_trips(
            repo, jobs, user_id=user_id, group=group, cursor=cursor, limit=limit, now=NOW
        )
        pages.append(str(len(page.items)))
        assert all(t.group == group for t in page.items)
        seen += [t.start_date.isoformat() for t in page.items]
        cursor = page.next_cursor
        if cursor is None:
            return seen, pages


async def exercise(db: Database) -> None:
    await ensure_indexes(db, {repository.COLLECTION: repository.INDEXES})
    repo = TripRepository(db)
    jobs = JobRepository(db)

    def d(n: int) -> date:
        return TODAY + timedelta(days=n)

    await db[repository.COLLECTION].insert_many(
        [
            trip("alice", d(10)),
            trip("alice", d(3), status="approved"),
            trip("alice", d(3), status="planning"),  # same start date: ordered by id
            trip("alice", d(-1)),  # started yesterday, still running today: not past
            trip("alice", d(5), status="in_review"),
            trip("alice", d(-30)),
            trip("alice", d(-10), status="in_review"),  # in review but over: past
            trip("alice", d(-3), days=3),  # ended yesterday
            trip("bob", d(4)),
        ]
    )

    upcoming, pages = await names(repo, jobs, "alice", "upcoming", limit=2)
    assert upcoming == [d(n).isoformat() for n in (-1, 3, 3, 10)]  # soonest first
    assert pages == ["2", "2"]  # no empty trailing page

    in_review, _ = await names(repo, jobs, "alice", "in_review")
    assert in_review == [d(5).isoformat()]

    past, pages = await names(repo, jobs, "alice", "past", limit=1)
    assert past == [d(n).isoformat() for n in (-3, -10, -30)]  # latest first
    assert pages == ["1", "1", "1"]

    assert (await names(repo, jobs, "bob", "upcoming"))[0] == [d(4).isoformat()]
    assert (await names(repo, jobs, "nobody", "past"))[0] == []

    one = await db[repository.COLLECTION].find_one({"user_id": "alice"})
    assert one is not None
    assert await repo.get(user_id="bob", trip_id=str(one["_id"])) is None
    assert await repo.get(user_id="alice", trip_id=str(one["_id"])) is not None

    indexes = await db[repository.COLLECTION].index_information()
    assert {"user_start_date", "user_status"} <= set(indexes)


def test_trips_listing() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
