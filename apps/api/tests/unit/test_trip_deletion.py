"""T-210 check: deleting a trip leaves no orphans (TRIP-06).

Every collection of a user's is placed: owned by a trip (by its id, or by one of its
jobs), owned by the user alone, or the trips collection itself. Then a delete on an
in-memory database, seeded for two trips of one user and one of another, leaves
nothing of that trip and everything else. tests/integration/test_trip_deletion_mongodb.py
does the same against MongoDB.
"""

import asyncio
from typing import Any

from bson import ObjectId

from app.modules.trips.deletion import BY_JOB, BY_TRIP, USER_LEVEL, TripDeletion
from app.modules.users import account_repository as accounts
from tests.unit.test_account_deletion import MemoryDb

ASHA, RAVI = str(ObjectId()), str(ObjectId())
GONE, KEPT, RAVIS = str(ObjectId()), str(ObjectId()), str(ObjectId())
OWNER = {GONE: ASHA, KEPT: ASHA, RAVIS: RAVI}
JOBS = {trip: [str(ObjectId()), str(ObjectId())] for trip in OWNER}


def test_every_collection_of_a_user_is_placed() -> None:
    placed = [*BY_TRIP, *BY_JOB, *USER_LEVEL, "trips"]
    assert len(placed) == len(set(placed)), "a collection is placed twice"
    users = {*accounts.BY_USER_ID, *accounts.BY_JOB}
    assert users == set(placed), "every user collection needs a place in trips/deletion.py"


def seeded() -> MemoryDb:
    db = MemoryDb()
    for trip, user in OWNER.items():
        db["trips"].docs.append({"_id": ObjectId(trip), "user_id": user})
        for job in JOBS[trip]:
            db["jobs"].docs.append({"_id": ObjectId(job), "user_id": user, "trip_id": trip,
                                    "status": "succeeded"})  # fmt: skip
            for collection, field in BY_JOB.items():
                doc: dict[str, Any] = {"_id": ObjectId(), field: job}
                if collection in accounts.BY_USER_ID:
                    doc["user_id"] = user
                db[collection].docs.append(doc)
        for collection in BY_TRIP:
            if collection != "jobs":
                db[collection].docs.append({"_id": ObjectId(), "user_id": user, "trip_id": trip})
    for user in (ASHA, RAVI):
        for collection in USER_LEVEL:
            db[collection].docs.append({"_id": ObjectId(), "user_id": user})
    return db


def of(doc: dict[str, Any], trip: str) -> bool:
    return (
        doc.get("_id") == ObjectId(trip)
        or doc.get("trip_id") == trip
        or any(doc.get(field) in JOBS[trip] for field in BY_JOB.values())
    )


def test_deleting_a_trip_leaves_nothing_of_it_and_everything_else() -> None:
    db = seeded()
    before = {name: len(c.docs) for name, c in db.items()}

    deleted = asyncio.run(TripDeletion(db).delete_trip(user_id=ASHA, trip_id=GONE))  # type: ignore[arg-type]

    for name, collection in db.items():
        assert not [d for d in collection.docs if of(d, GONE)], f"orphans in {name}"
        if name in USER_LEVEL:
            assert len(collection.docs) == before[name], name
        else:
            assert [d for d in collection.docs if of(d, KEPT)], name
            assert [d for d in collection.docs if of(d, RAVIS)], name
    assert deleted["trips"] == 1 and deleted["jobs"] == 2 and deleted["llm_calls"] == 2


def test_another_users_trip_is_not_touched() -> None:
    db = seeded()
    before = {name: len(c.docs) for name, c in db.items()}
    asyncio.run(TripDeletion(db).delete_trip(user_id=ASHA, trip_id=RAVIS))  # type: ignore[arg-type]
    assert {name: len(c.docs) for name, c in db.items()} == before


def test_an_active_job_is_seen() -> None:
    db = seeded()
    deletion = TripDeletion(db)  # type: ignore[arg-type]
    assert not asyncio.run(deletion.has_active_job(user_id=ASHA, trip_id=GONE))
    next(d for d in db["jobs"].docs if d["trip_id"] == GONE)["status"] = "running"
    assert asyncio.run(deletion.has_active_job(user_id=ASHA, trip_id=GONE))
    assert not asyncio.run(deletion.has_active_job(user_id=ASHA, trip_id=KEPT))
