"""T-120 against real MongoDB and Redis: the event log, the doorbell and the stream
(§13.1, §13.2, PLAN-07, PLAT-02).

Check: a reconnect resumes without gaps or duplicates. As in production, the "worker"
writes through its own Redis connection and only rings; the "API" holds the one
subscription and the stream. Needs MongoDB and Redis.
"""

import asyncio
import json
import random
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from arq.connections import ArqRedis
from bson import ObjectId
from redis.asyncio import ConnectionPool, Redis

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.core.rate_limit import MemoryRateLimiter
from app.modules.auth.tokens import create_access_token
from app.modules.jobs import events as job_events
from app.modules.jobs import repository
from app.modules.jobs.events import EventStore, RedisDoorbell
from app.modules.jobs.queue import ArqJobQueue
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.service import stream_events
from app.modules.trips import repository as trips_repository
from app.modules.trips.repository import TripRepository
from tests.integration.test_jobs_mongodb import api, fresh_settings, job_doc, trip_for
from tests.unit.job_fakes import FakeQueue

pytestmark = pytest.mark.integration

ALICE, BOB = str(ObjectId()), str(ObjectId())
UNREACHABLE = "redis://127.0.0.1:1/0"  # nothing listens on port 1


@dataclass
class World:
    db: Database
    api_redis: ArqRedis
    api: EventStore  # the API process: holds the subscription and the streams
    worker: EventStore  # the worker process: writes and rings, on its own connection
    job_id: str

    def stream(self, after: int = 0, *, poll_s: float = 0.5) -> AsyncGenerator[str, None]:
        return stream_events(
            JobRepository(self.db),
            TripRepository(self.db),
            self.api,
            ArqJobQueue(self.api_redis),
            user_id=ALICE,
            job_id=self.job_id,
            after=after,
            clock=lambda: datetime.now(UTC),
            poll_s=poll_s,
            keepalive_s=15,
            max_s=60,
        )

    async def write(self, store: EventStore, message: str, type_: str = "node.progress") -> None:
        written = await store.append(
            user_id=ALICE,
            job_id=self.job_id,
            type=type_,  # type: ignore[arg-type]
            message=message,
            now=datetime.now(UTC),
        )
        assert written is not None

    async def finish(self) -> None:
        await self.db[repository.COLLECTION].update_one(
            {"_id": ObjectId(self.job_id)}, {"$set": {"status": "succeeded"}}
        )


async def with_world(check: Callable[[World], Awaitable[None]], redis_url: str = "") -> None:
    settings = fresh_settings()
    url = redis_url or settings.redis_url
    mongo = make_client(settings)
    db: Database = mongo[settings.mongodb_db]
    api_redis, worker_redis = ArqRedis(ConnectionPool.from_url(url)), Redis.from_url(url)
    doorbell = RedisDoorbell(api_redis, retry_s=0.1)
    try:
        await ensure_indexes(
            db,
            {
                repository.COLLECTION: repository.INDEXES,
                job_events.COLLECTION: job_events.INDEXES,
            },
        )
        job = job_doc("trip-1", user_id=ALICE, status="running")
        job["created_at"] = job["updated_at"] = datetime.now(UTC)  # young: never "lost"
        inserted = await db[repository.COLLECTION].insert_one(job)
        doorbell.start()
        await check(
            World(
                db=db,
                api_redis=api_redis,
                api=EventStore(db, doorbell),
                worker=EventStore(db, RedisDoorbell(worker_redis)),
                job_id=str(inserted.inserted_id),
            )
        )
    finally:
        await doorbell.stop()
        await api_redis.aclose(close_connection_pool=True)
        await worker_redis.aclose()
        await mongo.drop_database(settings.mongodb_db)
        await mongo.close()


def run(check: Callable[[World], Awaitable[None]], redis_url: str = "") -> None:
    asyncio.run(asyncio.wait_for(with_world(check, redis_url), timeout=60))


def seq_of(chunk: str) -> int | None:
    return int(chunk.split("\n", 1)[0].removeprefix("id: ")) if chunk.startswith("id: ") else None


# --- The log ------------------------------------------------------------------------------


def test_the_log_is_unique_per_job_and_seq_and_expires() -> None:
    async def check(world: World) -> None:
        indexes = await world.db[job_events.COLLECTION].index_information()
        unique = indexes["job_seq_unique"]
        assert unique["key"] == [("job_id", 1), ("seq", 1)] and unique["unique"] is True
        assert indexes["at_ttl"]["expireAfterSeconds"] == 30 * 24 * 3600

    run(check)


def test_racing_writers_never_share_or_skip_a_seq() -> None:
    """Two processes with two writers each (parallel nodes), all writing one job at once:
    within a process they take turns, across processes the loser takes the next seq."""

    async def check(world: World) -> None:
        async def writer(store: EventStore, name: str) -> None:
            for n in range(25):
                await world.write(store, f"{name} {n}")

        await asyncio.gather(
            writer(world.worker, "a"),
            writer(world.worker, "b"),
            writer(world.api, "c"),
            writer(world.api, "d"),
        )
        written = await world.api.after(user_id=ALICE, job_id=world.job_id, after_seq=0, limit=1000)
        assert [e.seq for e in written] == list(range(1, 101))
        for name in "abcd":  # each writer's own events keep their order
            mine = [int(e.message.split()[1]) for e in written if e.message.startswith(name)]
            assert mine == list(range(25))

    run(check)


def test_events_are_their_owners_only() -> None:
    async def check(world: World) -> None:
        await world.write(world.worker, "private")
        theirs = await world.api.after(user_id=BOB, job_id=world.job_id, after_seq=0, limit=10)
        assert theirs == []

    run(check)


# --- The check -----------------------------------------------------------------------------


def test_a_reconnect_resumes_without_gaps_or_duplicates() -> None:
    """Two nodes write 60 events at once while the client's connection drops three times
    and comes back with Last-Event-ID. Every seq arrives once, in order."""

    async def check(world: World) -> None:
        rng = random.Random(20)

        async def node(name: str) -> None:
            for n in range(30):
                await world.write(world.worker, f"{name} {n}")
                await asyncio.sleep(rng.uniform(0, 0.004))

        async def worker() -> None:
            await asyncio.gather(node("places"), node("weather"))
            await world.finish()
            await world.write(world.worker, "Your plan is ready to review", "job.awaiting_review")

        writing = asyncio.create_task(worker())
        received: list[int] = []
        drops = sorted(rng.sample(range(5, 55), 3))
        while True:
            connection = world.stream(after=received[-1] if received else 0)
            dropped = False
            async for chunk in connection:
                if (seq := seq_of(chunk)) is not None:
                    received.append(seq)
                    if drops and len(received) == drops[0]:
                        drops.pop(0)
                        dropped = True
                        break
            await connection.aclose()
            if not dropped:
                break
            await asyncio.sleep(rng.uniform(0, 0.02))
        await writing
        assert received == list(range(1, 62))

    run(check)


def test_the_doorbell_brings_a_workers_event_at_once() -> None:
    """Pub/sub, not polling: the stream's poll is 30 s, the event arrives well within 1 s."""

    async def check(world: World) -> None:
        await world.write(world.worker, "first")
        connection = world.stream(poll_s=30)
        await anext(connection)  # retry
        assert seq_of(await anext(connection)) == 1
        took = []
        for n in range(2, 5):
            await asyncio.sleep(0.05)
            started = time.monotonic()
            await world.write(world.worker, f"event {n}")
            assert seq_of(await anext(connection)) == n
            took.append(time.monotonic() - started)
        await connection.aclose()
        assert max(took) < 1

    run(check)


def test_with_redis_unreachable_events_are_written_and_streams_poll() -> None:
    async def check(world: World) -> None:
        connection = world.stream(poll_s=0.05)
        await anext(connection)  # retry
        for n in range(1, 4):
            await world.write(world.worker, f"event {n}")  # asserts it was written
            assert seq_of(await anext(connection)) == n
        await connection.aclose()

    run(check, redis_url=UNREACHABLE)


# --- Over HTTP, on the real app -----------------------------------------------------------


def test_http_stream_and_poll_on_the_real_app() -> None:
    """The real app's startup (MongoDB, Redis, the doorbell), a real job, real events."""
    settings: Settings = fresh_settings()
    token = create_access_token(
        user_id=ALICE, role="user", settings=settings, now=datetime.now(UTC)
    )
    headers = {"Authorization": f"Bearer {token}"}

    async def setup() -> str:
        client = make_client(settings)
        try:
            trip = await client[settings.mongodb_db][trips_repository.COLLECTION].insert_one(
                trip_for(ALICE)
            )
            return str(trip.inserted_id)
        finally:
            await client.close()

    async def worker_ran(job_id: str) -> None:
        mongo, redis = make_client(settings), Redis.from_url(settings.redis_url)
        try:
            db = mongo[settings.mongodb_db]
            store = EventStore(db, RedisDoorbell(redis))
            for type_, message in [("job.started", "Planning started"), ("job.failed", "Failed")]:
                await store.append(
                    user_id=ALICE,
                    job_id=job_id,
                    type=type_,  # type: ignore[arg-type]
                    message=message,
                    now=datetime.now(UTC),
                )
            await db[repository.COLLECTION].update_one(
                {"_id": ObjectId(job_id)}, {"$set": {"status": "failed"}}
            )
        finally:
            await redis.aclose()
            await mongo.close()

    async def drop() -> None:
        client = make_client(settings)
        await client.drop_database(settings.mongodb_db)
        await client.close()

    try:
        trip_id = asyncio.run(setup())
        with api(settings, FakeQueue(), MemoryRateLimiter()) as client:  # `with`: startup runs
            accepted = client.post(f"/api/v1/trips/{trip_id}/generate", headers=headers)
            assert accepted.status_code == 202, accepted.text
            job_id = accepted.json()["job_id"]
            asyncio.run(worker_ran(job_id))

            body = client.get(f"/api/v1/jobs/{job_id}/events", headers=headers).text
            frames = [b for b in body.split("\n\n") if b.startswith("id: ")]
            assert [f.split("\n")[1] for f in frames] == [
                "event: job.queued",
                "event: job.started",
                "event: job.failed",
            ]
            resumed = client.get(
                f"/api/v1/jobs/{job_id}/events", headers={**headers, "Last-Event-ID": "1"}
            ).text
            assert [b.split("\n")[0] for b in resumed.split("\n\n") if b.startswith("id: ")] == [
                "id: 2",
                "id: 3",
            ]
            polled = client.get(f"/api/v1/jobs/{job_id}?after=2", headers=headers).json()
            assert [e["type"] for e in polled["events"]] == ["job.failed"]
            assert json.loads(frames[0].split("data: ", 1)[1])["message"] == "Queued for planning"
    finally:
        asyncio.run(drop())
