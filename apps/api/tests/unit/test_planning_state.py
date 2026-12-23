"""The graph state survives the checkpoint serializer exactly (T-121, §10.6).

LangGraph's serializer stores a Pydantic model as `model_dump()` and rebuilds it
with `cls(**data)`; if that raises, it falls back to an unvalidated copy without a
word. So each state model must rebuild from its own dump, and the strict allowlist
must revive these classes and nothing else.
"""

import asyncio
from collections.abc import Callable
from datetime import date
from typing import Any, get_type_hints

import pytest
from pydantic import BaseModel

from app.integrations.base import Unavailable
from app.planning.checkpointer import state_serializer
from app.planning.nodes.clusters import cluster_days
from app.planning.nodes.context import load_context
from app.planning.nodes.costs import estimate_costs
from app.planning.nodes.planner import planner
from app.planning.nodes.research import research_places
from app.planning.nodes.save import save_version
from app.planning.nodes.validate import validate
from app.planning.nodes.weather import fetch_weather
from app.planning.state import STATE_TYPES, PlanState
from tests.unit.planning_fakes import (
    FakeRates,
    FakeRouting,
    FakeWeather,
    World,
    all_unavailable,
    trip_doc,
)


def full_state(world: World) -> PlanState:
    state: PlanState = {}
    nodes = (
        load_context,
        research_places,
        fetch_weather,
        estimate_costs,
        cluster_days,
        planner,
        validate,
        save_version,
    )
    for node in nodes:
        state.update(asyncio.run(node(state, world.runtime())))
    return state


WORLDS: dict[str, Callable[[], World]] = {
    "curated": World,
    "map_only": lambda: World(
        trip=trip_doc(destination={"slug": None, "tier": "map_only", "lat": 24.58, "lon": 73.71})
    ),
    "converted": lambda: World(trip=trip_doc(budget={"amount_minor": 50_000, "currency": "USD"})),
    "nothing_available": lambda: World(
        trip=trip_doc(budget={"amount_minor": 50_000, "currency": "USD"}),
        weather=FakeWeather(all_unavailable(date(2027, 1, 14), 3)),
        rates=FakeRates(Unavailable("frankfurter", "fx_unavailable", "down")),
        routing=FakeRouting(down=True),
    ),
}


@pytest.mark.parametrize("name", list(WORLDS))
def test_every_state_value_round_trips(name: str) -> None:
    state = full_state(WORLDS[name]())
    serde = state_serializer()
    assert set(state) == {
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
    for key, value in state.items():
        assert isinstance(value, BaseModel)
        assert type(value)(**value.model_dump()) == value, key  # what the serializer does
        restored = serde.loads_typed(serde.dumps_typed(value))
        assert type(restored) is type(value), key
        assert restored == value, key


def test_the_allowlist_names_every_state_model() -> None:
    assert set(STATE_TYPES) == set(get_type_hints(PlanState).values())


class Stranger(BaseModel):
    secret: str


def test_other_classes_come_back_as_plain_data(caplog: Any) -> None:
    serde = state_serializer()
    restored = serde.loads_typed(serde.dumps_typed(Stranger(secret="x")))
    assert restored == {"secret": "x"}
