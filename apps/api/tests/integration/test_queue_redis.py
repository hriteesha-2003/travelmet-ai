"""The job queue and rate limits against real Redis, and a real arq worker run (T-119),
with the events it writes (T-120).

Each test uses its own arq queue name and rate-limit key, so a dev worker listening on
the default queue never picks up a test job. Needs Redis at REDIS_URL and MongoDB.
"""

import asyncio
import uuid
from datetime import UTC, datetime

import pytest
from arq.connections import ArqRedis
from arq.jobs import Job as ArqJob
from arq.jobs import JobStatus
from arq.worker import Worker, func
from bson import ObjectId
from redis.asyncio import ConnectionPool

from app.core.config import Settings
from app.core.db import ensure_indexes, make_client
from app.core.errors import AppError
from app.core.rate_limit import PREFIX, RedisRateLimiter
from app.modules.destinations.repository import DestinationRepository
from app.modules.destinations.service import within_search_limit
from app.modules.jobs import events as job_events
from app.modules.jobs import repository
from app.modules.jobs.events import EventStore, RedisDoorbell
from app.modules.jobs.queue import GENERATE_FUNCTION, ArqJobQueue
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.service import start_generation
from app.modules.trips import repository as trips_repository
from app.modules.trips.repository import TripRepository
from app.planning.workflow import JobContext, PlanningFailed, PlanningWorkflow, WorkflowResult
from app.workers.generation import GenerationDeps, generate_trip
from tests.integration.test_jobs_mongodb import trip_for
from tests.unit.job_fakes import GenerationOnly
from tests.unit.test_rate_limit import check_sliding_window

pytestmark = pytest.mark.integration


def redis_for(queue_name: str) -> ArqRedis:
    return ArqRedis(
        ConnectionPool.from_url(Settings(app_env="test").redis_url),
        default_queue_name=queue_name,
    )


def test_search_limit_answers_429_from_real_redis() -> None:
    """T-404: the autocomplete limit (§16.3) with counters in Redis, not the memory fake."""

    async def scenario() -> None:
        redis = redis_for("unused")
        user_id = f"test-{uuid.uuid4().hex}"
        limiter = RedisRateLimiter(redis)
        now = datetime.now(UTC)
        try:
            for _ in range(3):
                await within_search_limit(limiter, user_id=user_id, limit=3, window_s=60, now=now)
            with pytest.raises(AppError) as refused:
                await within_search_limit(limiter, user_id=user_id, limit=3, window_s=60, now=now)
            assert (refused.value.status_code, refused.value.code) == (429, "rate_limited")
            assert refused.value.headers == {"Retry-After": "60"}
        finally:
            await redis.delete(f"{PREFIX}autocomplete:{user_id}")
            await redis.aclose(close_connection_pool=True)

    asyncio.run(scenario())


def test_redis_rate_limiter_slides() -> None:
    async def scenario() -> None:
        redis = redis_for("unused")
        key = f"test:{uuid.uuid4().hex}"
        try:
            await check_sliding_window(RedisRateLimiter(redis), key)
        finally:
            await redis.delete(PREFIX + key, PREFIX + key + ":other")
            await redis.aclose(close_connection_pool=True)

    asyncio.run(scenario())


def test_arq_queue_enqueues_once_and_reports_alive() -> None:
    async def scenario() -> None:
        queue_name = f"test:queue:{uuid.uuid4().hex}"
        redis = redis_for(queue_name)
        queue = ArqJobQueue(redis)
        job_id = str(ObjectId())
        try:
            assert (
                await queue.is_alive(job_id) is False
            )  # never queued: lost if MongoDB says active
            await queue.enqueue_generation(job_id=job_id, user_id="u1")
            await queue.enqueue_generation(job_id=job_id, user_id="u1")  # a retry: no duplicate
            assert await queue.is_alive(job_id) is True
            assert await redis.zcard(queue_name) == 1
            info = await ArqJob(job_id, redis, _queue_name=queue_name).info()
            assert info is not None
            assert (info.function, info.args) == (GENERATE_FUNCTION, (job_id, "u1"))
        finally:
            await redis.delete(queue_name, f"arq:job:{job_id}")
            await redis.aclose(close_connection_pool=True)

    asyncio.run(scenario())


class NotReady(GenerationOnly):
    """Fails as the graph does until the Planner exists (T-123)."""

    async def run(self, job: JobContext) -> WorkflowResult:
        raise PlanningFailed("planner_not_ready", "Trip planning isn't available yet.")


class Succeeds(GenerationOnly):
    async def run(self, job: JobContext) -> WorkflowResult:
        await job.progress.node("started", "load_trip", "Loading the trip")
        await job.progress.node("completed", "load_trip", "Loaded a 3-day trip", {"days": 3})
        return WorkflowResult(version_id=f"version_of_{job.job_id}")


@pytest.mark.parametrize(
    ("workflow", "expected"),
    [
        (
            Succeeds(),
            (
                "succeeded",
                "in_review",
                ["job.queued", "job.started", "node.started", "node.completed"]
                + ["job.awaiting_review"],
            ),
        ),
        (NotReady(), ("failed", "draft", ["job.queued", "job.started", "job.failed"])),
    ],
)
def test_a_real_worker_runs_the_job(
    workflow: PlanningWorkflow, expected: tuple[str, str, list[str]]
) -> None:
    """API side (service) → Redis → arq worker → MongoDB, with nothing faked but the
    workflow and the clock."""

    async def scenario() -> None:
        settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
        mongo = make_client(settings)
        db = mongo[settings.mongodb_db]
        queue_name = f"test:queue:{uuid.uuid4().hex}"
        redis = redis_for(queue_name)
        user_id = str(ObjectId())
        rate_key = f"generate:{user_id}"
        job_id = ""
        try:
            await ensure_indexes(
                db,
                {
                    repository.COLLECTION: repository.INDEXES,
                    job_events.COLLECTION: job_events.INDEXES,
                },
            )
            trip = await db[trips_repository.COLLECTION].insert_one(trip_for(user_id))
            trip_id = str(trip.inserted_id)
            jobs, trips = JobRepository(db), TripRepository(db)
            events = EventStore(db, RedisDoorbell(redis))
            now = datetime.now(UTC)

            job_id = await start_generation(
                jobs,
                trips,
                DestinationRepository(db),
                ArqJobQueue(redis),
                RedisRateLimiter(redis),
                events,
                user_id=user_id,
                role="user",
                trip_id=trip_id,
                limit=5,
                window_s=3600,
                now=now,
            )
            queued = await jobs.get(user_id=user_id, job_id=job_id)
            assert queued is not None and queued["status"] == "queued"

            deps = GenerationDeps(
                jobs=jobs,
                trips=trips,
                events=events,
                workflow=workflow,
                clock=lambda: datetime.now(UTC),
                timeout_s=30,
            )
            worker = Worker(
                functions=[func(generate_trip, name=GENERATE_FUNCTION)],
                redis_pool=redis_for(queue_name),  # its own client: close() closes it
                queue_name=queue_name,
                burst=True,  # run what is queued, then stop
                handle_signals=False,
                poll_delay=0.05,
                ctx={"generation": deps},
            )
            await worker.main()
            await worker.close()

            done = await jobs.get(user_id=user_id, job_id=job_id)
            assert done is not None
            assert (done["status"], done["attempts"]) == (expected[0], 1)
            assert done["started_at"] is not None and done["finished_at"] is not None
            stored_trip = await trips.get(user_id=user_id, trip_id=trip_id)
            assert stored_trip is not None and stored_trip["status"] == expected[1]
            if expected[0] == "succeeded":
                assert done["result"] == {"version_id": f"version_of_{job_id}"}
            else:
                assert done["error"]["code"] == "planner_not_ready"
            status = await ArqJob(job_id, redis, _queue_name=queue_name).status()
            assert status == JobStatus.complete  # finished in arq too: no longer "alive"
            written = await events.after(user_id=user_id, job_id=job_id, after_seq=0, limit=50)
            assert [e.type for e in written] == expected[2]
            assert [e.seq for e in written] == list(range(1, len(expected[2]) + 1))
            if expected[0] == "succeeded":
                assert written[-1].data == {"version_id": f"version_of_{job_id}"}
            else:
                assert written[-1].data == {"code": "planner_not_ready"}
        finally:
            await redis.delete(queue_name, PREFIX + rate_key)
            if job_id:
                await redis.delete(f"arq:job:{job_id}", f"arq:result:{job_id}")
            await redis.aclose(close_connection_pool=True)
            await mongo.drop_database(settings.mongodb_db)
            await mongo.close()

    asyncio.run(scenario())
