"""Itinerary versions against a real MongoDB (T-125, T-130, §11.1, §11.2, §17).

The T-125 check at the storage level: saving a job's version again, even from two
writers at once, never adds a second version. A whole graph run that repeats the save
step after a crash is in tests/unit/test_planning_save.py.

T-130: a review decides a version once, atomically, and approving a `needs_review`
version needs the acknowledgement here too (ITIN-03). The graph's resume is in
tests/unit/test_planning_review.py.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database, Document, ensure_indexes, make_client
from app.modules.itinerary import repository
from app.modules.itinerary.repository import VersionRepository
from app.modules.trips import repository as trips_repository
from app.modules.trips.repository import TripRepository
from tests.integration.test_trips_mongodb import trip

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)
USER, OTHER = "u1", "u2"


async def with_db(check: Any) -> None:
    settings = Settings(
        app_env="test",
        mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}",
        jwt_secret=SecretStr("j" * 64),
    )
    client = make_client(settings)
    db: Database = client[settings.mongodb_db]
    try:
        await ensure_indexes(
            db,
            {
                repository.COLLECTION: repository.INDEXES,
                trips_repository.COLLECTION: trips_repository.INDEXES,
            },
        )
        await check(db)
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def version_of(
    job_id: str, trip_id: str = "trip_a", user_id: str = USER, status: str = "proposed"
) -> Any:
    def build(number: int) -> Document:
        return {
            "trip_id": trip_id,
            "user_id": user_id,
            "version": number,
            "status": status,
            "generation": {"job_id": job_id, "provider": "fake", "model": "m", "attempts": 1},
            "created_at": NOW,
        }

    return build


async def a_job_saves_one_version(db: Database) -> None:
    versions = VersionRepository(db)
    first = await versions.save_generated(
        user_id=USER, trip_id="trip_a", job_id="job_1", build=version_of("job_1")
    )
    again = await versions.save_generated(
        user_id=USER, trip_id="trip_a", job_id="job_1", build=version_of("job_1")
    )

    assert (first.version, first.created) == (1, True)
    assert (again.version_id, again.version, again.created) == (first.version_id, 1, False)
    assert await db[repository.COLLECTION].count_documents({}) == 1


def test_a_job_saves_one_version() -> None:
    asyncio.run(with_db(a_job_saves_one_version))


async def two_writers_for_one_job(db: Database) -> None:
    """Both look, both find nothing, both insert: the index lets one through."""
    versions = VersionRepository(db)
    saved = await asyncio.gather(
        *(
            versions.save_generated(
                user_id=USER, trip_id="trip_a", job_id="job_1", build=version_of("job_1")
            )
            for _ in range(4)
        )
    )

    assert len({s.version_id for s in saved}) == 1
    assert sum(s.created for s in saved) == 1
    assert await db[repository.COLLECTION].count_documents({}) == 1


def test_two_writers_for_one_job_still_save_one_version() -> None:
    asyncio.run(with_db(two_writers_for_one_job))


async def numbered_per_trip(db: Database) -> None:
    versions = VersionRepository(db)
    numbers = []
    for job, trip_id in [("j1", "trip_a"), ("j2", "trip_a"), ("j3", "trip_b"), ("j4", "trip_a")]:
        saved = await versions.save_generated(
            user_id=USER, trip_id=trip_id, job_id=job, build=version_of(job, trip_id)
        )
        numbers.append((trip_id, saved.version))

    assert numbers == [("trip_a", 1), ("trip_a", 2), ("trip_b", 1), ("trip_a", 3)]
    indexes = await db[repository.COLLECTION].index_information()
    assert indexes["trip_version"]["unique"] is True
    assert indexes["one_version_per_job"]["unique"] is True


def test_versions_are_numbered_per_trip() -> None:
    asyncio.run(with_db(numbered_per_trip))


async def owned(db: Database) -> None:
    versions = VersionRepository(db)
    saved = await versions.save_generated(
        user_id=USER, trip_id="trip_a", job_id="j1", build=version_of("j1")
    )

    assert (await versions.get(user_id=USER, version_id=saved.version_id)) is not None
    assert await versions.get(user_id=OTHER, version_id=saved.version_id) is None
    assert await versions.get(user_id=USER, version_id="not-an-id") is None
    assert await versions.for_job(user_id=OTHER, trip_id="trip_a", job_id="j1") is None
    with pytest.raises(ValueError, match="belong to this user"):
        await versions.save_generated(
            user_id=USER, trip_id="trip_a", job_id="j2", build=version_of("j2", user_id=OTHER)
        )


def test_versions_are_read_by_their_owner_only() -> None:
    asyncio.run(with_db(owned))


async def trip_points_at_its_version(db: Database) -> None:
    trips = TripRepository(db)
    trip_id = await trips.insert(trip(USER, NOW.date()))

    assert not await trips.set_current_version(
        user_id=OTHER, trip_id=trip_id, version_id="v1", now=NOW
    )
    for _ in range(2):  # saving it again is harmless
        assert await trips.set_current_version(
            user_id=USER, trip_id=trip_id, version_id="v1", now=NOW
        )
    doc = await trips.get(user_id=USER, trip_id=trip_id)
    assert doc is not None and doc["current_version_id"] == "v1"


def test_the_trip_points_at_its_newest_version() -> None:
    asyncio.run(with_db(trip_points_at_its_version))


def review_by(job_id: str, decision: str = "approve", *, ack: bool = False) -> Document:
    return {
        "decision": decision,
        "note": None,
        "acknowledged_issues": ack,
        "decided_at": NOW,
        "job_id": job_id,
        "thread_expired": False,
    }


async def decided_once(db: Database) -> None:
    versions = VersionRepository(db)
    saved = await versions.save_generated(
        user_id=USER, trip_id="trip_a", job_id="j1", build=version_of("j1")
    )
    vid = saved.version_id

    assert (
        await versions.decide(user_id=OTHER, version_id=vid, review=review_by("r1"), now=NOW)
        is None
    )
    approved = await versions.decide(user_id=USER, version_id=vid, review=review_by("r1"), now=NOW)
    assert approved is not None and approved["status"] == "approved"
    assert approved["review"]["job_id"] == "r1" and approved["updated_at"] == NOW
    # The same job again (a retry) gets the same answer; another job can't change it.
    again = await versions.decide(user_id=USER, version_id=vid, review=review_by("r1"), now=NOW)
    assert again is not None and again["status"] == "approved"
    late = review_by("r2", "reject")
    assert await versions.decide(user_id=USER, version_id=vid, review=late, now=NOW) is None
    doc = await versions.get(user_id=USER, version_id=vid)
    assert doc is not None and doc["status"] == "approved"


def test_a_version_is_decided_once() -> None:
    asyncio.run(with_db(decided_once))


async def acknowledged(db: Database) -> None:
    versions = VersionRepository(db)
    saved = await versions.save_generated(
        user_id=USER, trip_id="trip_a", job_id="j1", build=version_of("j1", status="needs_review")
    )
    vid = saved.version_id

    assert (
        await versions.decide(user_id=USER, version_id=vid, review=review_by("r1"), now=NOW) is None
    )
    ack = review_by("r2", ack=True)
    approved = await versions.decide(user_id=USER, version_id=vid, review=ack, now=NOW)
    assert approved is not None and approved["status"] == "approved"


def test_approving_needs_review_needs_the_acknowledgement() -> None:
    asyncio.run(with_db(acknowledged))


def planned(build: Any) -> Any:
    """A version with a plan in it, and more than the history reads of each stop."""

    def with_plan(number: int) -> Document:
        stop = {
            "id": "s1",
            "start": "09:00",
            "end": "10:30",
            "why": "Open early",
            "place": {"id": "p1", "name": "Indian Museum"},
        }
        days = [{"day": 1, "notes": ["A full day"], "slots": [stop]}]
        return {**build(number), "days": days, "fx": {"rate": 1.0}}

    return with_plan


async def superseded_and_listed(db: Database) -> None:
    versions = VersionRepository(db)
    ids = []
    for job in ("j1", "j2"):
        saved = await versions.save_generated(
            user_id=USER, trip_id="trip_a", job_id=job, build=planned(version_of(job))
        )
        ids.append(saved.version_id)
        await versions.decide(
            user_id=USER, version_id=saved.version_id, review=review_by(f"r-{job}"), now=NOW
        )

    assert (
        await versions.supersede_approved(user_id=USER, trip_id="trip_a", keep=ids[1], now=NOW) == 1
    )
    listed = await versions.list_for_trip(user_id=USER, trip_id="trip_a")
    assert [(str(d["_id"]), d["status"]) for d in listed] == [
        (ids[1], "approved"),
        (ids[0], "superseded"),
    ]
    # T-209: only what the history compares, never the whole plan.
    for doc in listed:
        assert "fx" not in doc and "generation" not in doc
        for day in doc["days"]:
            assert set(day) <= {"day", "slots"}
            for stop in day["slots"]:
                assert set(stop) <= {"id", "start", "place"} and set(stop["place"]) <= {"id"}
    assert await versions.list_for_trip(user_id=OTHER, trip_id="trip_a") == []


def test_a_newer_approval_supersedes_and_the_list_is_newest_first() -> None:
    asyncio.run(with_db(superseded_and_listed))


async def review_outcome(db: Database) -> None:
    trips = TripRepository(db)
    trip_id = await trips.insert(trip(USER, NOW.date()))

    assert not await trips.set_review_outcome(
        user_id=OTHER, trip_id=trip_id, status="approved", approved_version_id="v1", now=NOW
    )
    assert await trips.set_review_outcome(
        user_id=USER, trip_id=trip_id, status="approved", approved_version_id="v1", now=NOW
    )
    doc = await trips.get(user_id=USER, trip_id=trip_id)
    assert doc is not None
    assert (doc["status"], doc["approved_version_id"]) == ("approved", "v1")


def test_a_review_sets_the_trips_outcome() -> None:
    asyncio.run(with_db(review_outcome))
