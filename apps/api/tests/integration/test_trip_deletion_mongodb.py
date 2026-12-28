"""T-210 check against real MongoDB: deleting a trip leaves no orphans (TRIP-06).

Three trips (two of one user, one of another) each get versions, a candidate pool,
two jobs with their events, model calls and checkpoints. After deleting one, every
collection in the database is searched for anything of it, and the others are intact.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.main import INDEXES
from app.modules.trips.deletion import BY_JOB, TripDeletion

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


async def seed_trip(db: Database, uid: str) -> tuple[str, list[str]]:
    trip = ObjectId()
    tid = str(trip)
    await db["trips"].insert_one({"_id": trip, "user_id": uid, "status": "approved"})
    jobs = [ObjectId(), ObjectId()]
    for n, job in enumerate(jobs):
        jid = str(job)
        await db["jobs"].insert_one(
            {"_id": job, "user_id": uid, "trip_id": tid, "status": "succeeded"}
        )
        await db["job_events"].insert_one({"job_id": jid, "seq": 1, "user_id": uid})
        await db["llm_calls"].insert_one({"job_id": jid, "created_at": NOW})
        for collection in ("checkpoints", "checkpoint_writes"):
            await db[collection].insert_one(
                {"thread_id": jid, "checkpoint_ns": "", "checkpoint_id": uuid.uuid4().hex,
                 "task_id": "t", "idx": n, "created_at": NOW}
            )  # fmt: skip
    for version in (1, 2):
        await db["itinerary_versions"].insert_one(
            {"user_id": uid, "trip_id": tid, "version": version}
        )
    await db["trip_candidates"].insert_one({"user_id": uid, "trip_id": tid, "places": []})
    return tid, [str(j) for j in jobs]


def of(trip: str, jobs: list[str]) -> dict[str, Any]:
    by_job = [{field: {"$in": jobs}} for field in set(BY_JOB.values())]
    return {"$or": [{"_id": ObjectId(trip)}, {"trip_id": trip}, *by_job]}


async def exercise(db: Database) -> None:
    await ensure_indexes(db, INDEXES)
    asha, ravi = str(ObjectId()), str(ObjectId())
    gone = await seed_trip(db, asha)
    kept = await seed_trip(db, asha)
    ravis = await seed_trip(db, ravi)

    deleted = await TripDeletion(db).delete_trip(user_id=asha, trip_id=gone[0])

    for name in await db.list_collection_names():
        assert await db[name].count_documents(of(*gone)) == 0, f"orphans in {name}"
    for trip in (kept, ravis):
        for name in ("trips", "jobs", "job_events", "llm_calls", "checkpoints",
                     "itinerary_versions", "trip_candidates"):  # fmt: skip
            assert await db[name].count_documents(of(*trip)) > 0, name
    assert deleted["trips"] == 1 and deleted["itinerary_versions"] == 2
    assert deleted["checkpoints"] == 2 and deleted["job_events"] == 2

    # Another user's trip id deletes nothing.
    assert (await TripDeletion(db).delete_trip(user_id=asha, trip_id=ravis[0]))["trips"] == 0
    assert await db["trips"].count_documents({"_id": ObjectId(ravis[0])}) == 1


def test_deleting_a_trip_leaves_no_orphans() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
