"""The planning graph as the worker runs it (T-121, §10.1, §10.6, §13.3), on
LangGraph's InMemorySaver. The MongoDB checkpointer runs the same scenarios in
tests/integration/test_checkpointer_mongodb.py.
"""

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from contextlib import suppress
from typing import Any, cast

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.memory import InMemorySaver
from langsmith import utils as langsmith_utils

from app.integrations.base import Unavailable
from app.integrations.places import PlacesResult
from app.planning.checkpointer import state_serializer
from app.planning.graph import GraphWorkflow, build_graph
from app.planning.workflow import PlanningCancelled, PlanningFailed, WorkflowResult
from tests.unit.planning_fakes import FakePlaces, World

STATE_KEYS = {
    "context",
    "candidates",
    "weather",
    "costs",
    "clusters",
    "draft",
    "attempts",
    "issues",
    "saved",
}


def memory() -> InMemorySaver:
    """LangGraph's in-memory saver, with the production serializer (strict allowlist)."""
    return InMemorySaver(serde=state_serializer())


class WatchedSaver(InMemorySaver):
    """Signals when a channel's write has been saved: the moment a node's result is safe."""

    def __init__(self) -> None:
        super().__init__(serde=state_serializer())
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


def config(world: World) -> RunnableConfig:
    return {"configurable": {"thread_id": world.thread_id}}


async def history(saver: InMemorySaver, world: World) -> list[CheckpointTuple]:
    return [t async for t in saver.alist(config(world))][::-1]  # oldest first


def run(world: World, saver: InMemorySaver, *, worker_try: int = 1) -> WorkflowResult:
    return asyncio.run(GraphWorkflow(world.services(), saver).run(world.job(worker_try)))


def fails(world: World, saver: InMemorySaver) -> PlanningFailed:
    with pytest.raises(PlanningFailed) as failure:
        run(world, saver)
    return failure.value


def test_the_graph_has_the_blueprints_shape() -> None:
    graph = build_graph().compile().get_graph()
    edges = {(e.source, e.target, e.conditional) for e in graph.edges}
    assert edges == {
        ("__start__", "load_context", False),
        ("load_context", "research_places", False),
        ("research_places", "fetch_weather", False),
        ("research_places", "estimate_costs", False),
        ("fetch_weather", "cluster_days", False),
        ("estimate_costs", "cluster_days", False),
        ("cluster_days", "planner", False),
        # Revision routing (§10.5): a checked draft, another attempt, or onwards.
        ("planner", "validate", True),
        ("planner", "planner", True),
        ("planner", "save_version", True),
        ("validate", "planner", True),
        ("validate", "save_version", True),
        # Human review (T-130): the run pauses at human_review until a decision.
        ("save_version", "human_review", False),
        ("human_review", "apply_decision", False),
        ("apply_decision", "__end__", False),
    }


def test_a_run_saves_a_checkpoint_after_every_step() -> None:
    world, saver = World(), memory()
    result = run(world, saver)

    (version,) = world.versions.docs
    assert result.version_id == version["_id"]
    saved = asyncio.run(history(saver, world))
    assert [t.metadata["step"] for t in saved] == [-1, 0, 1, 2, 3, 4, 5, 6, 7]
    held = [STATE_KEYS & set(t.checkpoint["channel_values"]) for t in saved]
    assert held == [
        set(),  # the input
        set(),  # the run started
        {"context"},  # after load_context
        {"context", "candidates"},  # after research_places
        {"context", "candidates", "weather", "costs"},  # after fetch_weather ∥ estimate_costs
        STATE_KEYS - {"draft", "attempts", "issues", "saved"},  # after cluster_days
        STATE_KEYS - {"issues", "saved"},  # after planner
        STATE_KEYS - {"saved"},  # after validate: a clean draft, so no revision
        STATE_KEYS,  # after save_version
    ]
    final = saved[-1].checkpoint["channel_values"]
    assert final["context"].destination == "Jaipur"
    assert final["costs"].currency == "INR"
    assert len(final["weather"].days) == 3
    assert [d.day for d in final["clusters"].days] == [1, 2, 3]
    assert [d.day for d in final["draft"].days] == [1, 2, 3]
    # A step's results are saved as it finishes, against the checkpoint it ran from.
    written = [sorted(STATE_KEYS & {w[1] for w in t.pending_writes or []}) for t in saved]
    assert written == [
        [],
        ["context"],
        ["candidates"],
        ["costs", "weather"],
        ["clusters"],
        ["attempts", "draft"],
        ["draft", "issues"],
        ["saved"],
        [],
    ]

    kinds = world.progress.kinds()
    assert kinds[:4] == [
        ("load_context", "started"),
        ("load_context", "completed"),
        ("research_places", "started"),
        ("research_places", "completed"),
    ]
    assert sorted(kinds[4:8]) == [  # in parallel: either may report first
        ("estimate_costs", "completed"),
        ("estimate_costs", "started"),
        ("fetch_weather", "completed"),
        ("fetch_weather", "started"),
    ]
    assert kinds[8:] == [
        ("cluster_days", "started"),
        ("cluster_days", "completed"),
        ("planner", "started"),
        ("planner", "completed"),
        ("validate", "started"),
        ("validate", "completed"),
        ("save_version", "started"),
        ("save_version", "completed"),
    ]


def test_a_stopped_run_resumes_from_its_last_checkpoint() -> None:
    """A worker dies while the weather call hangs and costs has finished (§13.3).
    arq runs the job again: only the weather step runs; costs keeps its result."""
    world, saver = World(), WatchedSaver()
    world.weather.hold = asyncio.Event()

    async def stop_part_way() -> None:
        first = asyncio.create_task(GraphWorkflow(world.services(), saver).run(world.job()))
        async with asyncio.timeout(10):
            await world.weather.called.wait()
            await saver.saved["costs"].wait()
        first.cancel()
        with suppress(asyncio.CancelledError):
            await first

    asyncio.run(stop_part_way())
    graph = build_graph().compile(checkpointer=saver)
    stopped = asyncio.run(graph.aget_state(config(world)))
    assert stopped.next == ("fetch_weather",)
    events_before = len(world.progress.events)

    world.weather.hold = None
    result = run(world, saver, worker_try=2)

    assert result.version_id == world.versions.only_id()
    assert len(world.places.calls) == 1  # research was not repeated
    assert len(world.rates.calls) == 1  # nor were costs
    assert len(world.weather.calls) == 2
    assert world.progress.kinds()[events_before:] == [
        ("fetch_weather", "started"),
        ("fetch_weather", "completed"),
        ("cluster_days", "started"),
        ("cluster_days", "completed"),
        ("planner", "started"),
        ("planner", "completed"),
        ("validate", "started"),
        ("validate", "completed"),
        ("save_version", "started"),
        ("save_version", "completed"),
    ]
    done = asyncio.run(graph.aget_state(config(world)))
    assert done.next == ("human_review",)  # waiting for the user (T-130)
    assert STATE_KEYS <= set(done.values)


def test_a_finished_run_is_not_repeated() -> None:
    world, saver = World(), memory()
    first = run(world, saver)
    events = len(world.progress.events)

    again = run(world, saver, worker_try=2)  # e.g. the worker stopped before recording it

    assert again == first
    assert len(world.progress.events) == events
    assert len(world.places.calls) == 1
    assert len(world.routing.calls) == 4  # the pool's table, then one per day
    assert len(world.routing.route_calls) == 3  # each day's line, once
    assert len(world.planner.requests) == 1  # no second LLM call
    assert world.versions.calls == 1


def test_an_expected_failure_ends_the_run() -> None:
    down = Unavailable("overpass", "places_unavailable", "Overpass could not finish the search.")
    world, saver = World(places=FakePlaces(down)), memory()
    failure = fails(world, saver)

    assert failure.code == "places_unavailable"
    assert world.weather.calls == [] and world.rates.calls == [] and world.routing.calls == []
    assert world.planner.requests == []
    assert world.progress.kinds()[-1] == ("research_places", "failed")


@pytest.fixture
def tracing_on(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The environment asks for LangSmith tracing (it must not matter, §16.8)."""
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "http://127.0.0.1:9")  # nothing listens there
    cast(Any, langsmith_utils.get_env_var).cache_clear()
    yield
    monkeypatch.undo()
    cast(Any, langsmith_utils.get_env_var).cache_clear()


def test_runs_are_never_traced(tracing_on: Any) -> None:
    seen: list[bool | str] = []

    class Spy(FakePlaces):
        async def around(
            self, lat: float, lon: float, *, radius_m: int | None = None
        ) -> PlacesResult | Unavailable:
            seen.append(langsmith_utils.tracing_is_enabled())
            return await super().around(lat, lon, radius_m=radius_m)

    assert langsmith_utils.tracing_is_enabled()  # outside a run the environment would win
    world = World(places=Spy())
    run(world, memory())
    assert seen == [False]


# --- T-208: cancel at the next node boundary (PLAN-10, §13.4) ----------------------------


def stop_once(world: World, done: str) -> Any:
    """A user who cancels as soon as `done` has completed."""

    async def asked() -> bool:
        return (done, "completed") in world.progress.kinds()

    return asked


def cancelled(world: World, saver: InMemorySaver) -> None:
    with pytest.raises(PlanningCancelled):
        run(world, saver)


def test_a_cancel_stops_the_run_before_the_next_node() -> None:
    world = World()
    world.stop_requested = stop_once(world, "research_places")
    cancelled(world, memory())

    started = [node for node, event in world.progress.kinds() if event == "started"]
    assert "research_places" in started
    assert "cluster_days" not in started and "planner" not in started
    assert world.planner.requests == [] and world.versions.docs == []


def test_a_model_call_under_way_finishes_then_the_run_stops() -> None:
    """§13.4: the Planner's call is not killed mid-request; nothing after it runs."""
    world = World()

    async def during_planner() -> bool:
        return bool(world.planner.requests)

    world.stop_requested = during_planner
    cancelled(world, memory())

    assert len(world.planner.requests) == 1
    assert ("planner", "completed") in world.progress.kinds()
    assert not world.progress.of("validate") and world.versions.docs == []


def test_once_the_version_is_saved_a_cancel_is_too_late() -> None:
    world = World()

    async def after_saving() -> bool:
        return bool(world.versions.docs)

    world.stop_requested = after_saving
    result = run(world, memory())
    assert result.version_id == world.versions.only_id()


def test_without_a_cancel_the_run_is_unchanged() -> None:
    world = World()

    async def never() -> bool:
        return False

    world.stop_requested = never
    assert run(world, memory()).version_id
