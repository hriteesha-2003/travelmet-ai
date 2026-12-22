"""T-120: the job event stream and its doorbell (§13.1, §13.2, PLAN-07, PLAT-02).

Check: a reconnect resumes without gaps or duplicates. Here against in-memory fakes;
against real MongoDB and Redis in tests/integration/test_job_events.py.
"""

import asyncio
import logging
import random
import time
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from bson import ObjectId
from pymongo.errors import PyMongoError
from redis.asyncio import Redis

from app.core.db import Database
from app.modules.jobs.events import EventStore, LocalDoorbell, RedisDoorbell
from app.modules.jobs.queue import JobQueue
from app.modules.jobs.repository import JobRepository
from app.modules.jobs.router import _resume_from
from app.modules.jobs.schemas import EventType, JobEvent
from app.modules.jobs.service import STREAM_BATCH, sse, stream_events
from app.modules.trips.repository import TripRepository
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeQueue, FakeTrips

ALICE = str(ObjectId())
NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


class World:
    """One job and everything a stream reads, all in memory."""

    def __init__(self, status: str = "running", age: timedelta = timedelta(0)) -> None:
        self.jobs, self.trips, self.queue = FakeJobs(), FakeTrips(), FakeQueue()
        self.events = FakeEvents()
        trip_id = self.trips.add(ALICE, status="planning")
        oid = ObjectId()
        self.job_id = str(oid)
        self.jobs.docs[self.job_id] = {
            "_id": oid,
            "user_id": ALICE,
            "trip_id": trip_id,
            "type": "generate",
            "status": status,
            "attempts": 1,
            "trip_status_before": "draft",
            "created_at": NOW - age,
            "updated_at": NOW - age,
        }
        self.queue.alive.add(self.job_id)

    async def write(self, type_: EventType = "node.progress", message: str = "step") -> None:
        await self.events.append(
            user_id=ALICE, job_id=self.job_id, type=type_, message=message, now=NOW
        )

    def finish(self, status: str = "succeeded") -> None:
        self.jobs.docs[self.job_id]["status"] = status

    def stream(
        self,
        after: int = 0,
        *,
        poll_s: float = 0.01,
        keepalive_s: float = 60.0,
        max_s: float = 30.0,
    ) -> AsyncGenerator[str, None]:
        return stream_events(
            cast(JobRepository, self.jobs),
            cast(TripRepository, self.trips),
            cast(EventStore, self.events),
            cast(JobQueue, self.queue),
            user_id=ALICE,
            job_id=self.job_id,
            after=after,
            clock=lambda: NOW,
            poll_s=poll_s,
            keepalive_s=keepalive_s,
            max_s=max_s,
        )


def seq_of(chunk: str) -> int | None:
    return int(chunk.split("\n", 1)[0].removeprefix("id: ")) if chunk.startswith("id: ") else None


async def read_all(chunks: AsyncIterator[str]) -> list[str]:
    return [chunk async for chunk in chunks]


def run(scenario: Any) -> Any:
    return asyncio.run(asyncio.wait_for(scenario, timeout=10))


# --- The check: reconnecting loses nothing and repeats nothing ---------------------------


@pytest.mark.parametrize("drops", [[1], [5, 6], [3, 17, 18, 30], [39], [40]])
def test_a_reconnect_resumes_without_gaps_or_duplicates(drops: list[int]) -> None:
    """A worker writes 40 events at its own pace; the client's connection drops after
    the listed counts and comes back with Last-Event-ID each time."""

    async def scenario() -> None:
        world, total, rng = World(), 40, random.Random(7)

        async def worker() -> None:
            for n in range(1, total):
                await world.write(message=f"step {n}")
                await asyncio.sleep(rng.uniform(0, 0.002))
            world.finish()
            await world.write("job.awaiting_review", "Your plan is ready to review")

        writing = asyncio.create_task(worker())
        received: list[int] = []
        pending = list(drops)
        while True:
            connection = world.stream(after=received[-1] if received else 0)
            dropped = False
            async for chunk in connection:
                if (seq := seq_of(chunk)) is not None:
                    received.append(seq)
                if pending and len(received) == pending[0]:
                    pending.pop(0)
                    dropped = True
                    break  # the connection drops here...
            await connection.aclose()
            assert world.events.doorbell.listening(world.job_id) == 0
            if not dropped:
                break
            await asyncio.sleep(rng.uniform(0, 0.01))  # ...and comes back a moment later
        await writing
        assert received == list(range(1, total + 1))

    run(scenario())


def test_the_stream_ends_at_a_terminal_event() -> None:
    async def scenario() -> None:
        world = World()
        for type_ in ("job.queued", "job.started", "job.awaiting_review", "node.progress"):
            await world.write(type_)  # the last one should never exist: it is not sent
        chunks = await read_all(world.stream())
        assert chunks[0] == "retry: 3000\n\n"
        assert [seq_of(c) for c in chunks[1:]] == [1, 2, 3]

    run(scenario())


def test_new_events_arrive_on_the_doorbell_not_the_poll() -> None:
    async def scenario() -> None:
        world = World()
        await world.write("job.queued")
        connection = world.stream(poll_s=30)  # a poll would take 30 s
        assert await anext(connection) == "retry: 3000\n\n"
        assert seq_of(await anext(connection)) == 1
        started = time.monotonic()
        writer = asyncio.create_task(world.write("job.started"))
        assert seq_of(await anext(connection)) == 2
        assert time.monotonic() - started < 1
        await writer
        await connection.aclose()

    run(scenario())


def test_without_the_doorbell_the_stream_still_polls() -> None:
    class Silent(LocalDoorbell):
        async def ring(self, job_id: str) -> None:
            pass  # Redis is down: no ring reaches anyone

    async def scenario() -> None:
        world = World()
        world.events.doorbell = Silent()
        connection = world.stream(poll_s=0.01)
        await anext(connection)  # retry
        writer = asyncio.create_task(world.write("job.started"))
        assert seq_of(await anext(connection)) == 1
        await writer
        await connection.aclose()

    run(scenario())


def test_a_backlog_bigger_than_a_batch_goes_out_whole_and_in_order() -> None:
    async def scenario() -> None:
        world = World()
        for _ in range(STREAM_BATCH * 2 + 50):
            await world.write()
        await world.write("job.failed")
        chunks = await read_all(world.stream(after=10))
        assert [seq_of(c) for c in chunks[1:]] == list(range(11, STREAM_BATCH * 2 + 52))

    run(scenario())


# --- How a stream ends when no terminal event comes ---------------------------------------


def test_a_job_that_ended_without_a_terminal_event_ends_the_stream() -> None:
    """A pre-T-120 job, or one whose last write failed: GET /jobs/{id} has the outcome."""

    async def scenario() -> None:
        world = World(status="failed")
        await world.write("job.queued")
        chunks = await read_all(world.stream())
        assert [seq_of(c) for c in chunks[1:]] == [1]

    run(scenario())


def test_a_terminal_event_just_behind_the_status_is_still_sent() -> None:
    async def scenario() -> None:
        world = World()
        world.finish()  # status first; the event follows a moment later, as in the worker

        async def late() -> None:
            await asyncio.sleep(0.05)
            await world.write("job.awaiting_review")

        writer = asyncio.create_task(late())
        chunks = await read_all(world.stream(poll_s=5))  # woken by the doorbell, not the poll
        await writer
        assert [seq_of(c) for c in chunks[1:]] == [1]

    run(scenario())


def test_the_stream_settles_a_lost_job() -> None:
    async def scenario() -> None:
        world = World(status="queued", age=timedelta(minutes=5))
        world.queue.alive.clear()  # no worker will ever run it
        chunks = await read_all(world.stream())
        [event] = [JobEvent.model_validate_json(c.split("data: ", 1)[1]) for c in chunks[1:]]
        assert (event.type, event.data) == ("job.failed", {"code": "job_lost"})
        assert world.jobs.docs[world.job_id]["status"] == "failed"

    run(scenario())


def test_a_quiet_stream_keeps_the_connection_alive_until_its_cap() -> None:
    async def scenario() -> None:
        world = World()
        chunks = await read_all(world.stream(poll_s=0.01, keepalive_s=0.05, max_s=0.3))
        assert chunks[0] == "retry: 3000\n\n"
        assert len(chunks) > 2 and set(chunks[1:]) == {": keepalive\n\n"}

    run(scenario())


def test_a_cancelled_stream_leaves_the_doorbell() -> None:
    """A client disconnect cancels the stream mid-wait; nothing may be left behind."""

    async def scenario() -> None:
        world = World()
        reading = asyncio.create_task(read_all(world.stream(poll_s=30)))
        await asyncio.sleep(0.05)
        assert world.events.doorbell.listening(world.job_id) == 1
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading
        assert world.events.doorbell.listening(world.job_id) == 0

    run(scenario())


# --- Pieces --------------------------------------------------------------------------------


def test_a_frame_is_id_event_and_one_line_of_json() -> None:
    event = JobEvent(
        job_id="j1",
        seq=7,
        type="node.completed",
        node="cluster_days",
        message="Grouped 38 places\ninto 3 days",  # a newline must not split the frame
        data={"places": 38, "days": 3},
        at=NOW,
    )
    frame = sse(event)
    assert frame.startswith("id: 7\nevent: node.completed\ndata: {")
    assert frame.endswith("}\n\n") and frame.count("\n") == 4
    assert JobEvent.model_validate_json(frame.split("data: ", 1)[1].strip()) == event


@pytest.mark.parametrize(
    ("header", "seq"),
    [(None, 0), ("", 0), ("12", 12), (" 7 ", 7), ("-3", 0), ("abc", 0), ("1e3", 0)],
)
def test_last_event_id_is_read_as_a_seq(header: str | None, seq: int) -> None:
    assert _resume_from(header) == seq


def test_a_ring_before_the_wait_is_not_lost() -> None:
    async def scenario() -> None:
        doorbell = LocalDoorbell()
        with doorbell.listen("j1") as listener, doorbell.listen("j2") as other:
            await doorbell.ring("j1")
            assert await listener.wait(0) is True
            assert await listener.wait(0.01) is False  # one ring wakes once
            assert await other.wait(0.01) is False  # another job's ring is not ours
        assert doorbell.listening("j1") == 0

    run(scenario())


def test_ringing_never_fails_when_redis_is_unreachable(caplog: pytest.LogCaptureFixture) -> None:
    async def scenario() -> None:
        redis = Redis.from_url("redis://127.0.0.1:1/0")  # nothing listens on port 1
        doorbell = RedisDoorbell(redis)
        with doorbell.listen("j1") as listener:
            await doorbell.ring("j1")
            assert await listener.wait(0) is True  # this process's streams still wake
        await redis.aclose()

    with caplog.at_level(logging.INFO):
        run(scenario())
    assert any(r.getMessage() == "job_doorbell_ring_failed" for r in caplog.records)


def test_an_event_that_cannot_be_written_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Down:
        async def find_one(self, *_: Any, **__: Any) -> None:
            raise PyMongoError("no primary")

    class Db:
        def __getitem__(self, name: str) -> Down:
            return Down()

    store = EventStore(cast(Database, Db()), LocalDoorbell())
    with caplog.at_level(logging.WARNING):
        written = run(
            store.append(user_id=ALICE, job_id="j1", type="job.started", message="m", now=NOW)
        )
    assert written is None
    [record] = [r for r in caplog.records if r.getMessage() == "job_event_write_failed"]
    assert record.__dict__["reason"] == "PyMongoError"
