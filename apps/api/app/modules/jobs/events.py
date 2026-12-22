"""Job progress events: the `job_events` log and its doorbell (§13.1, §13.2, PLAN-07, PLAT-02).

MongoDB is the log. An event's `seq` is one more than the job's last, and the unique
index on (job_id, seq) lets only one writer take each number. So seq N+1 is only ever
written after N exists, and a reader that has seen N+1 has everything before it. That
is what lets a stream resume after `Last-Event-ID` with no gap and no duplicate
(T-120). A failed write takes no number, so there are no holes, and numbering simply
continues when arq runs a job again after a worker crash (§13.3). Within a process,
a job's writes take turns (parallel nodes never race); a writer in another process
that loses the race waits a moment and takes the next number.

Redis pub/sub is only a doorbell. After each write the writer rings `job-events:{id}`.
Each API process holds one subscription and wakes its open streams for that job, and
they read MongoDB for everything after the last seq they sent. A lost or late ring can
only delay an event, never drop or repeat one; with Redis down, streams read MongoDB
every couple of seconds instead.

Events report; they don't decide. The job document holds the outcome, so a failed
event write is logged and the job carries on.
"""

import asyncio
import logging
import random
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from datetime import datetime, timedelta
from typing import Annotated, Any
from weakref import WeakValueDictionary

from fastapi import Depends, Request
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError, PyMongoError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.clock import Clock
from app.core.db import Database
from app.modules.jobs.schemas import EventType, JobEvent
from app.planning.workflow import NodeEvent

logger = logging.getLogger(__name__)

COLLECTION = "job_events"
RETENTION = timedelta(days=30)
INDEXES = [
    IndexModel([("job_id", ASCENDING), ("seq", ASCENDING)], unique=True, name="job_seq_unique"),
    IndexModel(
        [("at", ASCENDING)], expireAfterSeconds=int(RETENTION.total_seconds()), name="at_ttl"
    ),
]
CHANNEL_PREFIX = "job-events:"
APPEND_TRIES = 20  # rounds lost to writers in other processes; in practice one at most
RING_TIMEOUT_S = 1.0  # a ring is a courtesy: never hold up the job for it

NODE_TYPES: dict[NodeEvent, EventType] = {
    "started": "node.started",
    "progress": "node.progress",
    "retrying": "node.retrying",
    "completed": "node.completed",
    "failed": "node.failed",
}


# --- The doorbell -------------------------------------------------------------------------


class Listener:
    """One open stream's wake-up flag."""

    def __init__(self) -> None:
        self._rung = asyncio.Event()

    def ring(self) -> None:
        self._rung.set()

    async def wait(self, timeout_s: float) -> bool:
        """True as soon as the doorbell rings (or if it rang since the last wait),
        False after `timeout_s` of quiet."""
        try:
            async with asyncio.timeout(timeout_s):
                await self._rung.wait()
        except TimeoutError:
            return False
        self._rung.clear()
        return True


class LocalDoorbell:
    """Rings reach listeners in this process only. Tests use it; `RedisDoorbell` builds on it."""

    def __init__(self) -> None:
        self._listeners: dict[str, set[Listener]] = {}

    async def ring(self, job_id: str) -> None:
        self.wake(job_id)

    def wake(self, job_id: str) -> None:
        for listener in self._listeners.get(job_id, ()):
            listener.ring()

    def wake_all(self) -> None:
        for listeners in self._listeners.values():
            for listener in listeners:
                listener.ring()

    @contextmanager
    def listen(self, job_id: str) -> Iterator[Listener]:
        """Listen before reading the log, so a write in between still wakes the reader.
        Leaving does no I/O, so it holds even when a client disconnect cancels the stream."""
        listener = Listener()
        self._listeners.setdefault(job_id, set()).add(listener)
        try:
            yield listener
        finally:
            listeners = self._listeners.get(job_id)
            if listeners is not None:
                listeners.discard(listener)
                if not listeners:
                    del self._listeners[job_id]

    def listening(self, job_id: str) -> int:
        return len(self._listeners.get(job_id, ()))


class RedisDoorbell(LocalDoorbell):
    """Rings go out over Redis pub/sub, so the worker's rings reach the API process that
    holds the stream. Each API process keeps one pattern subscription (`start`), however
    many streams are open. The worker only rings, so it never starts one."""

    def __init__(self, redis: Redis, *, retry_s: float = 2.0) -> None:
        super().__init__()
        self._redis = redis
        self._retry_s = retry_s
        self._task: asyncio.Task[None] | None = None

    async def ring(self, job_id: str) -> None:
        self.wake(job_id)  # this process's streams at once; others through Redis
        try:
            async with asyncio.timeout(RING_TIMEOUT_S):
                await self._redis.publish(CHANNEL_PREFIX + job_id, b"")
        except (RedisError, OSError, TimeoutError):
            logger.info("job_doorbell_ring_failed", extra={"job_id": job_id})

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._subscribe(), name="job-doorbell")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def _subscribe(self) -> None:
        while True:
            pubsub = self._redis.pubsub(ignore_subscribe_messages=True)
            try:
                await pubsub.psubscribe(CHANNEL_PREFIX + "*")
                self.wake_all()  # rings sent while unsubscribed are lost: re-read now
                async for message in pubsub.listen():
                    if message["type"] == "pmessage":
                        self.wake(_job_id(message["channel"]))
            except (RedisError, OSError):
                logger.info("job_doorbell_reconnecting")
            finally:
                with suppress(RedisError, OSError):
                    await pubsub.aclose()  # type: ignore[no-untyped-call]  # untyped in redis-py
            await asyncio.sleep(self._retry_s)


def _job_id(channel: bytes | str) -> str:
    name = channel.decode() if isinstance(channel, bytes) else channel
    return name.removeprefix(CHANNEL_PREFIX)


# --- The log ------------------------------------------------------------------------------


class EventStore:
    """One per process (the API's startup, the worker's), so a job's writes from this
    process take their seqs in turn."""

    def __init__(self, db: Database, doorbell: LocalDoorbell) -> None:
        self._events = db[COLLECTION]
        self._doorbell = doorbell
        self._writing: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    async def append(
        self,
        *,
        user_id: str,
        job_id: str,
        type: EventType,
        message: str,
        now: datetime,
        node: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> JobEvent | None:
        """Write the job's next event and ring the doorbell. None if it couldn't be written."""
        lock = self._writing.get(job_id)
        if lock is None:
            lock = self._writing[job_id] = asyncio.Lock()
        async with lock:
            event = await self._write(
                user_id, job_id, type=type, node=node, message=message, data=data, now=now
            )
        if event is not None:
            await self._doorbell.ring(job_id)
        return event

    async def _write(
        self,
        user_id: str,
        job_id: str,
        *,
        type: EventType,
        node: str | None,
        message: str,
        data: dict[str, Any] | None,
        now: datetime,
    ) -> JobEvent | None:
        try:
            for attempt in range(1, APPEND_TRIES + 1):
                last = await self._events.find_one(
                    {"job_id": job_id, "user_id": user_id},
                    {"seq": 1},
                    sort=[("seq", DESCENDING)],
                )
                event = JobEvent(
                    job_id=job_id,
                    seq=last["seq"] + 1 if last else 1,
                    type=type,
                    node=node,
                    message=message,
                    data=data or {},
                    at=now,
                )
                try:
                    await self._events.insert_one({**event.model_dump(), "user_id": user_id})
                except DuplicateKeyError:
                    # Another process took this seq: step aside a moment, then take the next.
                    await asyncio.sleep(random.uniform(0, 0.003 * attempt))
                    continue
                return event
            reason = "contention"
        except PyMongoError as error:
            reason = error.__class__.__name__
        logger.warning(
            "job_event_write_failed", extra={"job_id": job_id, "type": type, "reason": reason}
        )
        return None

    async def after(
        self, *, user_id: str, job_id: str, after_seq: int, limit: int
    ) -> list[JobEvent]:
        """The job's events with seq > after_seq, oldest first."""
        cursor = self._events.find(
            {"job_id": job_id, "user_id": user_id, "seq": {"$gt": after_seq}},
            {"_id": 0, "user_id": 0},
            sort=[("seq", ASCENDING)],
            limit=limit,
        )
        return [JobEvent.model_validate(doc) async for doc in cursor]

    def listen(self, job_id: str) -> AbstractContextManager[Listener]:
        return self._doorbell.listen(job_id)


class JobProgress:
    """A running job's `JobContext.progress`: writes the node events its nodes report,
    e.g. `node("completed", "cluster_days", "Grouped 38 places into 3 days", {...})`."""

    def __init__(self, store: EventStore, *, user_id: str, job_id: str, clock: Clock) -> None:
        self._store = store
        self._user_id = user_id
        self._job_id = job_id
        self._clock = clock

    async def node(
        self, event: NodeEvent, node: str, message: str, data: dict[str, Any] | None = None
    ) -> None:
        await self._store.append(
            user_id=self._user_id,
            job_id=self._job_id,
            type=NODE_TYPES[event],
            node=node,
            message=message,
            data=data,
            now=self._clock(),
        )


def get_event_store(request: Request) -> EventStore:
    store: EventStore = request.app.state.events  # made once, at startup
    return store


EventStoreDep = Annotated[EventStore, Depends(get_event_store)]
