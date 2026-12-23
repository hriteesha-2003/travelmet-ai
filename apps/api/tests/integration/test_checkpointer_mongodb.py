"""MongoCheckpointer against a real MongoDB (T-121, §10.6, §13.3).

LangGraph's InMemorySaver is the reference: real graph runs are recorded on it, the
same calls are replayed into MongoDB, and every read must give the same answer.
Then a run is stopped part-way and resumed on a fresh checkpointer, as a second
worker would after a crash.
"""

import asyncio
import copy
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    empty_checkpoint,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.types import ERROR

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.planning import checkpointer
from app.planning.checkpointer import MongoCheckpointer, state_serializer
from app.planning.graph import GraphWorkflow, build_graph
from app.planning.workflow import PlanningFailed
from tests.unit.planning_fakes import NOW, World

pytestmark = pytest.mark.integration


@asynccontextmanager
async def database() -> AsyncIterator[Database]:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    try:
        db = client[settings.mongodb_db]
        await ensure_indexes(db, checkpointer.INDEXES)
        yield db
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def in_db(test: Callable[[Database], Awaitable[None]]) -> None:
    async def go() -> None:
        async with database() as db:
            await test(db)

    asyncio.run(go())


def plain(config: RunnableConfig) -> RunnableConfig:
    """What a saver may read from a run's config: the ids and run metadata, without
    LangGraph's internal entries (`__pregel_runtime` holds the run's live services)."""
    configurable = {k: v for k, v in config["configurable"].items() if not k.startswith("__")}
    return {"metadata": dict(config.get("metadata") or {}), "configurable": configurable}


class Recorder(InMemorySaver):
    """InMemorySaver that keeps every write LangGraph makes, to replay elsewhere."""

    def __init__(self) -> None:
        super().__init__(serde=state_serializer())
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.saved: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        args = (plain(config), checkpoint, metadata, new_versions)
        self.calls.append(("aput", copy.deepcopy(args)))
        return await super().aput(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        args = (plain(config), list(writes), task_id, task_path)
        self.calls.append(("aput_writes", copy.deepcopy(args)))
        await super().aput_writes(config, writes, task_id, task_path)
        for channel, _ in writes:
            self.saved[channel].set()


class Watched(MongoCheckpointer):
    """Signals when a channel's write is in MongoDB."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.saved: defaultdict[str, asyncio.Event] = defaultdict(asyncio.Event)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await super().aput_writes(config, writes, task_id, task_path)
        for channel, _ in writes:
            self.saved[channel].set()


def conf(thread_id: str, checkpoint_id: str | None = None) -> RunnableConfig:
    configurable: dict[str, Any] = {"thread_id": thread_id, "checkpoint_ns": ""}
    if checkpoint_id:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


def same(t: CheckpointTuple | None) -> tuple[Any, ...] | None:
    """A tuple's content; configs reduced to the ids they carry."""
    if t is None:
        return None

    def ids(c: RunnableConfig | None) -> tuple[Any, ...] | None:
        if c is None:
            return None
        return tuple(
            c["configurable"].get(k) for k in ("thread_id", "checkpoint_ns", "checkpoint_id")
        )

    return (ids(t.config), t.checkpoint, t.metadata, ids(t.parent_config), t.pending_writes)


async def listed(saver: Any, config: RunnableConfig | None, **kw: Any) -> list[Any]:
    return [same(t) async for t in saver.alist(config, **kw)]


async def record_runs() -> Recorder:
    """Two real runs: one to the end, one stopped while the weather call hangs."""
    recorder = Recorder()
    done = World(thread_id="finished")
    with suppress(PlanningFailed):
        await GraphWorkflow(done.services(), recorder).run(done.job())

    stopped = World(thread_id="stopped")
    stopped.weather.hold = asyncio.Event()
    recorder.saved.clear()
    task = asyncio.create_task(GraphWorkflow(stopped.services(), recorder).run(stopped.job()))
    async with asyncio.timeout(10):
        await stopped.weather.called.wait()
        await recorder.saved["costs"].wait()  # costs runs beside weather and finishes
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    return recorder


def test_it_answers_exactly_as_the_in_memory_saver() -> None:
    async def test(db: Database) -> None:
        memory = await record_runs()
        mongo = MongoCheckpointer(db)
        for method, args in memory.calls:
            await getattr(mongo, method)(*copy.deepcopy(args))

        for thread in ("finished", "stopped"):
            everything = await listed(memory, conf(thread))
            assert everything == await listed(mongo, conf(thread))
            assert len(everything) == (8 if thread == "finished" else 4)
            assert same(await memory.aget_tuple(conf(thread))) == same(
                await mongo.aget_tuple(conf(thread))
            )
            ids = [
                t.config["configurable"]["checkpoint_id"] async for t in memory.alist(conf(thread))
            ]
            for checkpoint_id in ids:
                assert same(await memory.aget_tuple(conf(thread, checkpoint_id))) == same(
                    await mongo.aget_tuple(conf(thread, checkpoint_id))
                )
            for kw in (
                {"limit": 2},
                {"limit": 0},
                {"before": conf(thread, ids[1])},
                {"before": conf(thread, ids[1]), "limit": 1},
                {"filter": {"step": 1}},
                {"filter": {"source": "loop"}},
                {"filter": {"source": "input", "step": -1}},
                {"filter": {"step": 99}},
            ):
                assert await listed(memory, conf(thread), **kw) == await listed(
                    mongo, conf(thread), **kw
                )
            only = conf(thread, ids[2])
            assert await listed(memory, only) == await listed(mongo, only)
            assert len(await listed(mongo, only)) == 1

        # The stopped run's latest checkpoint still holds the costs result as a pending
        # write: what lets the resumed run skip that step.
        latest = await mongo.aget_tuple(conf("stopped"))
        assert latest is not None
        assert "costs" in {w[1] for w in latest.pending_writes or []}

        every_thread = {t[0] for t in await listed(mongo, None)}
        assert every_thread == {t[0] for t in await listed(memory, None)}
        assert await mongo.aget_tuple(conf("nobody")) is None
        assert await memory.aget_tuple(conf("nobody")) is None

        await mongo.adelete_thread("stopped")
        await memory.adelete_thread("stopped")
        assert await mongo.aget_tuple(conf("stopped")) is None
        assert (
            await db[checkpointer.WRITES_COLLECTION].count_documents({"thread_id": "stopped"}) == 0
        )
        assert await listed(mongo, conf("finished")) == await listed(memory, conf("finished"))

    in_db(test)


def test_ordinary_writes_are_kept_once_and_special_ones_replaced() -> None:
    async def test(db: Database) -> None:
        memory, mongo = InMemorySaver(serde=state_serializer()), MongoCheckpointer(db)
        start = empty_checkpoint()
        for saver in (memory, mongo):
            saved = await saver.aput(conf("w"), start, {"source": "input", "step": -1}, {})
            await saver.aput_writes(saved, [("a", 1), ("b", 2)], "task-1")
            await saver.aput_writes(saved, [("a", 9)], "task-1")  # a repeated task: kept first
            await saver.aput_writes(saved, [(ERROR, "first")], "task-2")
            await saver.aput_writes(saved, [(ERROR, "second")], "task-2")  # replaced
            await saver.aput_writes(saved, [], "task-3")
        expected = [("task-1", "a", 1), ("task-1", "b", 2), ("task-2", ERROR, "second")]
        for saver in (memory, mongo):
            got = await saver.aget_tuple(conf("w"))
            assert got is not None and got.pending_writes == expected

    in_db(test)


def test_a_stopped_run_resumes_on_another_worker() -> None:
    """§13.3: arq runs the job again on a new worker; the run continues from MongoDB."""

    async def test(db: Database) -> None:
        world = World(thread_id=f"job-{uuid.uuid4().hex[:6]}")
        world.weather.hold = asyncio.Event()
        first_worker = Watched(db)
        task = asyncio.create_task(GraphWorkflow(world.services(), first_worker).run(world.job()))
        async with asyncio.timeout(10):
            await world.weather.called.wait()
            await first_worker.saved["costs"].wait()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

        world.weather.hold = None
        second_worker = MongoCheckpointer(db)
        with pytest.raises(PlanningFailed) as failure:
            await GraphWorkflow(world.services(), second_worker).run(world.job(worker_try=2))

        assert failure.value.code == "save_not_ready"
        assert (len(world.places.calls), len(world.rates.calls), len(world.weather.calls)) == (
            1,
            1,
            2,
        )
        state = (
            await build_graph()
            .compile(checkpointer=second_worker)
            .aget_state(conf(world.thread_id))
        )
        assert state.next == ()
        assert state.values["costs"].currency == "INR"
        assert state.values["weather"].days[0].source.status == "forecast"
        assert state.values["clusters"].days[0].day == 1
        assert state.values["draft"].days[0].day == 1
        assert state.values["issues"].replan == []
        assert len(world.planner.requests) == 1  # the Planner ran once, on the second worker
        # One checkpoint per step: input, start, context, candidates, weather ∥ costs,
        # clusters, planner, validate.
        stored = db[checkpointer.COLLECTION]
        assert await stored.count_documents({"thread_id": world.thread_id}) == 8

    in_db(test)


def test_both_collections_expire_after_30_days() -> None:
    async def test(db: Database) -> None:
        saver = MongoCheckpointer(db, clock=lambda: NOW)
        saved = await saver.aput(conf("t"), empty_checkpoint(), {"step": -1}, {})
        await saver.aput_writes(saved, [("a", 1)], "task-1")

        for name, unique in (
            (checkpointer.COLLECTION, "thread_checkpoint_unique"),
            (checkpointer.WRITES_COLLECTION, "write_unique"),
        ):
            indexes = await db[name].index_information()
            assert indexes["created_at_ttl"]["expireAfterSeconds"] == 30 * 24 * 3600
            assert indexes[unique]["unique"] is True
            doc = await db[name].find_one({"thread_id": "t"})
            assert doc is not None and doc["created_at"] == NOW

    in_db(test)
