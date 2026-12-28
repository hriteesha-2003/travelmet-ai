"""T-309 check against real MongoDB: deleting an account leaves nothing of it in any
collection, and everything of another user (AUTH-07, §16.9).

Every collection gets documents of both users, written by the app's own repositories
where they exist, and shaped like theirs (with their unique fields) where the worker
writes them. After the delete, every collection in the database is searched.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.main import INDEXES
from app.modules.assistant.repository import ConversationRepository
from app.modules.auth.repository import UserRepository
from app.modules.auth.resets_repository import ResetRepository
from app.modules.auth.sessions_repository import RefreshTokenRepository
from app.modules.feedback.repository import FeedbackRepository
from app.modules.itinerary.repository import VersionRepository
from app.modules.sharing.repository import ShareRepository
from app.modules.users.account_repository import BY_JOB, SHARED, AccountRepository
from app.modules.users.preferences_repository import PreferencesRepository

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


async def seed(db: Database, email: str) -> tuple[str, list[str]]:
    """One user with a sign-in, a reset link, preferences, a trip, two jobs with their
    events, checkpoints and model calls, a version, the trip's candidate pool, a
    conversation with the assistant, a rating and a share link. Returns (user id, job
    ids)."""
    user = await UserRepository(db).create(name="T", email=email, password_hash="x")
    uid = user.id
    await RefreshTokenRepository(db).create(
        user_id=uid,
        family_id=uuid.uuid4().hex,
        token_hash=uuid.uuid4().hex,
        now=NOW,
        expires_at=NOW + timedelta(days=7),
    )
    await ResetRepository(db).create(
        user_id=uid, token_hash=uuid.uuid4().hex, now=NOW, expires_at=NOW + timedelta(minutes=30)
    )
    await PreferencesRepository(db).put(user_id=uid, values={"pace": "relaxed"}, now=NOW)
    trip = ObjectId()
    await db["trips"].insert_one({"_id": trip, "user_id": uid, "status": "approved"})
    jobs = [ObjectId(), ObjectId()]
    for n, job in enumerate(jobs):
        jid = str(job)
        await db["jobs"].insert_one(
            {"_id": job, "user_id": uid, "trip_id": str(trip), "status": "succeeded"}
        )
        await db["job_events"].insert_one({"job_id": jid, "seq": 1, "user_id": uid})
        await db["llm_calls"].insert_one({"job_id": jid, "created_at": NOW})
        for collection in ("checkpoints", "checkpoint_writes"):
            await db[collection].insert_one(
                {
                    "thread_id": jid,
                    "checkpoint_ns": "",
                    "checkpoint_id": uuid.uuid4().hex,
                    "task_id": "t",
                    "idx": n,
                    "created_at": NOW,
                }
            )
    version = ObjectId()
    await db["itinerary_versions"].insert_one(
        {
            "_id": version,
            "user_id": uid,
            "trip_id": str(trip),
            "version": 1,
            "generation": {"job_id": str(jobs[0])},
        }
    )
    tid = str(trip)
    await VersionRepository(db).save_candidates(
        user_id=uid, trip_id=tid, pool={"user_id": uid, "trip_id": tid, "saved_at": NOW}
    )
    message = {"id": str(ObjectId()), "role": "user", "text": "Is it rainy?", "created_at": NOW}
    await ConversationRepository(db).append(user_id=uid, trip_id=tid, messages=[message], now=NOW)
    target = {"type": "activity", "id": "a1", "version_id": str(version)}
    await FeedbackRepository(db).rate(
        user_id=uid,
        fields={"target": target, "trip_id": tid, "rating": "up", "reason": None, "place": None},
        now=NOW,
    )
    await ShareRepository(db).create(user_id=uid, trip_id=tid, token=uuid.uuid4().hex, now=NOW)
    return uid, [str(j) for j in jobs]


def owned_by(uid: str, jobs: list[str]) -> dict[str, Any]:
    by_job = [{field: {"$in": jobs}} for field in set(BY_JOB.values())]
    return {"$or": [{"_id": ObjectId(uid)}, {"user_id": uid}, *by_job]}


async def exercise(db: Database) -> None:
    await ensure_indexes(db, INDEXES)
    asha, asha_jobs = await seed(db, "asha@example.com")
    ravi, ravi_jobs = await seed(db, "ravi@example.com")
    await db["cache"].insert_one({"provider": "photon", "expires_at": NOW + timedelta(days=1)})
    await db["destinations"].insert_one({"slug": "jaipur"})

    deleted = await AccountRepository(db).delete_all(user_id=asha)

    names = set(await db.list_collection_names())
    assert names == set(INDEXES), "the seed should touch every collection the app creates"
    for name in names:
        assert await db[name].count_documents(owned_by(asha, asha_jobs)) == 0, name
        if name not in SHARED:
            assert await db[name].count_documents(owned_by(ravi, ravi_jobs)) > 0, name
    assert await db["cache"].count_documents({}) == 1
    assert deleted["users"] == 1 and deleted["checkpoints"] == 2


def test_deleting_an_account_empties_every_collection_of_it() -> None:
    async def run() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        client = make_client(settings)
        try:
            await exercise(client[settings.mongodb_db])
        finally:
            await client.drop_database(settings.mongodb_db)
            await client.close()

    asyncio.run(run())
