"""Jobs against a real MongoDB (PLAN-01, PLAT-01).

T-119 check: a job survives an API restart, and a second request while it is active
is a 409. One app instance accepts the job and shuts down; a new instance on the same
database still reads it and refuses a second generation.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.core.rate_limit import MemoryRateLimiter, get_rate_limiter
from app.main import create_app
from app.modules.auth.tokens import create_access_token
from app.modules.jobs import repository
from app.modules.jobs.queue import get_job_queue
from app.modules.jobs.repository import ActiveJobExists, JobRepository
from app.modules.trips import repository as trips_repository
from tests.integration.test_trips_mongodb import trip
from tests.unit.job_fakes import FakeQueue

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


def fresh_settings() -> Settings:
    return Settings(
        app_env="test",
        mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}",
        jwt_secret=SecretStr("j" * 64),
    )


def job_doc(trip_id: str, user_id: str = "u1", status: str = "queued") -> dict[str, Any]:
    return {
        "user_id": user_id,
        "trip_id": trip_id,
        "type": "generate",
        "status": status,
        "thread_id": "t",
        "attempts": 0,
        "error": None,
        "result": None,
        "created_at": NOW,
        "updated_at": NOW,
    }


async def with_db(check: Any) -> None:
    settings = fresh_settings()
    client = make_client(settings)
    db: Database = client[settings.mongodb_db]
    try:
        await ensure_indexes(db, {repository.COLLECTION: repository.INDEXES})
        await check(db)
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


# --- The repository on real MongoDB ------------------------------------------------------


async def one_active_job_per_trip(db: Database) -> None:
    jobs = JobRepository(db)
    first = await jobs.insert(job_doc("trip_a"))
    with pytest.raises(ActiveJobExists):
        await jobs.insert(job_doc("trip_a"))  # the index refuses, whatever the caller checked
    await jobs.insert(job_doc("trip_b"))  # another trip is fine

    assert await jobs.finish(user_id="u1", job_id=first, status="failed", now=NOW)
    second = await jobs.insert(job_doc("trip_a"))  # finished jobs don't count
    active = await jobs.active_for_trip(user_id="u1", trip_id="trip_a")
    assert active is not None and str(active["_id"]) == second

    indexes = await db[repository.COLLECTION].index_information()
    assert indexes["one_active_job_per_trip"]["unique"] is True
    assert indexes["finished_at_ttl"]["expireAfterSeconds"] == 30 * 24 * 3600


def test_one_active_job_per_trip() -> None:
    asyncio.run(with_db(one_active_job_per_trip))


async def active_jobs_of_trips(db: Database) -> None:
    """T-126: a page of trips learns each one's job in progress in one query."""
    jobs = JobRepository(db)
    running = await jobs.insert(job_doc("trip_a", status="running"))
    await jobs.insert(job_doc("trip_b", status="failed"))
    queued = await jobs.insert(job_doc("trip_c"))
    await jobs.insert(job_doc("trip_d", user_id="u2"))

    found = await jobs.active_for_trips(user_id="u1", trip_ids=["trip_a", "trip_b", "trip_d"])

    assert found == {"trip_a": running}
    assert await jobs.active_for_trips(user_id="u1", trip_ids=["trip_c"]) == {"trip_c": queued}
    assert await jobs.active_for_trips(user_id="u1", trip_ids=[]) == {}


def test_a_page_of_trips_finds_its_active_jobs() -> None:
    asyncio.run(with_db(active_jobs_of_trips))


async def an_answer_is_not_planning(db: Database) -> None:
    """T-303: an assistant job holds the trip's one active slot, but a trip being
    answered about isn't listed as being planned."""
    jobs = JobRepository(db)
    answering = await jobs.insert({**job_doc("trip_a"), "type": "assistant"})
    with pytest.raises(ActiveJobExists):
        await jobs.insert(job_doc("trip_a"))  # no plan while it answers
    assert await jobs.active_for_trips(user_id="u1", trip_ids=["trip_a"]) == {}
    active = await jobs.active_for_trip(user_id="u1", trip_id="trip_a")
    assert active is not None and str(active["_id"]) == answering


def test_an_assistant_job_blocks_planning_but_is_not_planning() -> None:
    asyncio.run(with_db(an_answer_is_not_planning))


async def claim_and_finish(db: Database) -> None:
    jobs = JobRepository(db)
    job_id = await jobs.insert(job_doc("trip_c"))
    later = NOW + timedelta(minutes=3)

    claimed = await jobs.claim(user_id="u1", job_id=job_id, now=NOW)
    assert claimed is not None
    assert (claimed["status"], claimed["attempts"], claimed["started_at"]) == ("running", 1, NOW)
    again = await jobs.claim(user_id="u1", job_id=job_id, now=later)  # re-run after a crash
    assert again is not None
    assert (again["attempts"], again["started_at"]) == (2, NOW)  # first start kept

    assert await jobs.claim(user_id="someone_else", job_id=job_id, now=later) is None
    assert not await jobs.finish(user_id="someone_else", job_id=job_id, status="failed", now=later)
    assert await jobs.finish(
        user_id="u1", job_id=job_id, status="succeeded", result={"version_id": "v1"}, now=later
    )
    assert not await jobs.finish(user_id="u1", job_id=job_id, status="failed", now=later)
    assert await jobs.claim(user_id="u1", job_id=job_id, now=later) is None  # never re-run

    stored = await jobs.get(user_id="u1", job_id=job_id)
    assert stored is not None
    assert (stored["status"], stored["result"], stored["finished_at"]) == (
        "succeeded",
        {"version_id": "v1"},
        later,
    )
    assert await jobs.get(user_id="someone_else", job_id=job_id) is None


def test_claim_and_finish() -> None:
    asyncio.run(with_db(claim_and_finish))


async def cancelling(db: Database) -> None:
    """T-208: a queued job ends at once; a running one is flagged for its worker."""
    jobs = JobRepository(db)
    queued = await jobs.insert(job_doc("trip_q"))
    assert not await jobs.request_cancel(user_id="u1", job_id=queued, now=NOW)  # not running
    assert await jobs.finish(
        user_id="u1", job_id=queued, status="cancelled", now=NOW, only_from=("queued",)
    )

    running = await jobs.insert(job_doc("trip_r"))
    await jobs.claim(user_id="u1", job_id=running, now=NOW)
    assert not await jobs.finish(  # a worker has it: only the worker ends it
        user_id="u1", job_id=running, status="cancelled", now=NOW, only_from=("queued",)
    )
    assert not await jobs.cancel_requested(user_id="u1", job_id=running)
    assert not await jobs.request_cancel(user_id="someone_else", job_id=running, now=NOW)
    assert await jobs.request_cancel(user_id="u1", job_id=running, now=NOW)
    assert await jobs.cancel_requested(user_id="u1", job_id=running)
    assert not await jobs.cancel_requested(user_id="someone_else", job_id=running)


def test_cancelling() -> None:
    asyncio.run(with_db(cancelling))


# --- T-119 check: the job survives an API restart; a second request is 409 ---------------


def trip_for(user_id: str) -> dict[str, Any]:
    """A complete trip document starting in 30 days (tier unchecked: plannable)."""
    return trip(user_id, (datetime.now(UTC) + timedelta(days=30)).date())


def api(settings: Settings, queue: FakeQueue, limiter: MemoryRateLimiter) -> TestClient:
    """A fresh app instance, as after a restart. Redis-backed parts are fakes that keep
    their state across instances, as Redis would."""
    app = create_app(settings)
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    return TestClient(app)


def test_job_survives_api_restart_and_second_request_is_409() -> None:
    settings = fresh_settings()
    user_id = str(ObjectId())
    token = create_access_token(
        user_id=user_id, role="user", settings=settings, now=datetime.now(UTC)
    )
    headers = {"Authorization": f"Bearer {token}"}
    queue, limiter = FakeQueue(), MemoryRateLimiter()

    async def add_trip() -> str:
        client = make_client(settings)
        try:
            result = await client[settings.mongodb_db][trips_repository.COLLECTION].insert_one(
                trip_for(user_id)
            )
            return str(result.inserted_id)
        finally:
            await client.close()

    async def drop() -> None:
        client = make_client(settings)
        await client.drop_database(settings.mongodb_db)
        await client.close()

    try:
        trip_id = asyncio.run(add_trip())
        with api(settings, queue, limiter) as before:  # `with` runs startup and shutdown
            accepted = before.post(f"/api/v1/trips/{trip_id}/generate", headers=headers)
            assert accepted.status_code == 202, accepted.text
            job_id = accepted.json()["job_id"]
            first_read = before.get(f"/api/v1/jobs/{job_id}", headers=headers).json()

        with api(settings, queue, limiter) as after:  # the API restarted
            read = after.get(f"/api/v1/jobs/{job_id}", headers=headers)
            assert read.status_code == 200
            assert read.json() == first_read
            assert read.json()["status"] == "queued"

            second = after.post(f"/api/v1/trips/{trip_id}/generate", headers=headers)
            assert second.status_code == 409
            assert second.json()["error"]["code"] == "job_active"
            assert second.json()["error"]["details"] == {"job_id": job_id, "type": "generate"}

            trip = after.get(f"/api/v1/trips/{trip_id}", headers=headers)
            assert trip.json()["status"] == "planning"
        assert queue.enqueued == [(job_id, user_id)]  # queued once, never twice
    finally:
        asyncio.run(drop())
