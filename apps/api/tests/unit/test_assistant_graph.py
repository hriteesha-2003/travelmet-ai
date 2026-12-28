"""T-302 (ASST-01, ASST-03): the assistant's graph with read-only tools.

The check: it says "unavailable" when a tool fails. A lookup that fails, crashes or has
nothing to look at comes back `unavailable`; the answer request tells the model so,
and the reply carries our own sentence about it whatever the model writes (§14).
The model is the scripted fake; the services are the planning fakes.
"""

import asyncio
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from app.assistant.context import AssistantContext, Said, load_context
from app.assistant.graph import AssistantDeps, AssistantGraph, Reply, ToolUse
from app.assistant.tools import Offered, Tools, choice_schema
from app.core.db import Document
from app.integrations.base import Unavailable
from app.llm.base import LlmError
from app.llm.calls import LlmClient, MemoryCallLog
from app.llm.fake import FakeProvider
from app.modules.itinerary.schemas import ItineraryVersion
from app.modules.trips.service import to_trip
from app.modules.users.schemas import Preferences
from tests.unit.planning_fakes import (
    NOW,
    USER,
    FakeDatasets,
    FakePlaces,
    FakeWeather,
    all_unavailable,
    trip_doc,
)

FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"
QUESTION = "Will it rain on day 1, and is there somewhere to eat near the palace?"
ANSWER = "Day 1 looks dry and warm. For food near the palace, try one of the places listed."


def golden(**over: Any) -> ItineraryVersion:
    doc = json.loads((FIXTURES / "jaipur_proposed.json").read_text(encoding="utf-8"))
    return ItineraryVersion.model_validate({**doc, **over})


def context(
    *,
    version: ItineraryVersion | None = None,
    question: str = QUESTION,
    history: tuple[Said, ...] = (),
    notes: str | None = None,
) -> AssistantContext:
    trip = to_trip(trip_doc(notes=notes, current_version_id="v1"), NOW.date())
    plan = version if version is not None else golden()
    return AssistantContext(
        trip=trip,
        version=plan,
        version_id="v1",
        preferences=Preferences(interests=["history"], pace="relaxed"),
        history=history,
        question=question,
    )


def tools(**over: Any) -> Tools:
    parts: dict[str, Any] = {
        "places": FakePlaces(),
        "weather": FakeWeather(),
        "datasets": FakeDatasets(),
        "default_radius_m": 8000,
        "clock": lambda: NOW,
        **over,
    }
    return Tools(**parts)


def choice(*calls: dict[str, Any]) -> str:
    return json.dumps({"tools": list(calls)})


class Run:
    def __init__(self, *replies: str | LlmError, **tool_parts: Any) -> None:
        self.provider = FakeProvider(list(replies))
        self.log = MemoryCallLog()
        self.deltas: list[str] = []
        self.progress: list[str] = []
        self.tools = tools(**tool_parts)

    async def _delta(self, piece: str) -> None:
        self.deltas.append(piece)

    async def _progress(self, _node: str, message: str) -> None:
        self.progress.append(message)

    def reply(self, ctx: AssistantContext | None = None) -> Reply:
        deps = AssistantDeps(
            llm=LlmClient(self.provider, self.log, clock=lambda: NOW),
            tools=self.tools,
            job_id="job-1",
            on_delta=self._delta,
            progress=self._progress,
        )
        return asyncio.run(AssistantGraph().reply(deps, ctx or context()))

    def payloads(self) -> list[dict[str, Any]]:
        return [json.loads(r.messages[1].content) for r in self.provider.requests]


def first_stop(version: ItineraryVersion) -> str:
    return version.days[0].slots[0].id


# --- The T-302 check: a failed lookup is said to be unavailable ---------------------------


def test_a_weather_service_that_fails_is_said_unavailable() -> None:
    weather = FakeWeather(all_unavailable(NOW.date(), 3))
    run = Run(choice({"name": "weather", "day": 1}), ANSWER, weather=weather)
    reply = run.reply()

    assert reply.notices == [
        "The weather is unavailable right now: the weather service didn't answer."
    ]
    assert reply.tools == [ToolUse("weather", "unavailable", "weather_unavailable")]
    # The model is told, as data, before it writes a word.
    (lookup,) = run.payloads()[1]["lookups"]
    assert lookup["status"] == "unavailable"
    assert "unavailable" in lookup["result"]["unavailable"]


def test_openstreetmap_down_makes_nearby_places_unavailable() -> None:
    down = Unavailable("overpass", "provider_timeout", "No answer.")
    version = golden()
    call = {"name": "nearby_places", "near": first_stop(version), "kind": "food"}
    run = Run(choice(call), ANSWER, places=FakePlaces(down))
    reply = run.reply(context(version=version))

    assert reply.notices == [
        "Nearby places are unavailable right now: OpenStreetMap didn't answer."
    ]
    assert reply.tools == [ToolUse("nearby_places", "unavailable", "provider_timeout")]


def test_a_lookup_that_crashes_is_unavailable_not_a_failed_answer() -> None:
    class Broken:
        async def for_dates(self, *_: Any, **__: Any) -> Any:
            raise RuntimeError("boom")

    run = Run(choice({"name": "weather"}), ANSWER, weather=Broken())
    reply = run.reply()
    assert reply.text == ANSWER
    assert reply.notices == ["The weather is unavailable right now."]


def test_no_prices_means_the_budget_is_unavailable() -> None:
    run = Run(choice({"name": "budget"}), ANSWER)
    reply = run.reply(context(version=golden(budget=None)))
    assert reply.notices == ["The budget is unavailable: there are no prices for this destination."]


def test_with_no_plan_the_itinerary_is_unavailable() -> None:
    ctx = context()
    no_plan = dataclasses.replace(ctx, version=None, version_id=None)
    run = Run(choice({"name": "itinerary"}), ANSWER)
    reply = run.reply(no_plan)
    assert reply.notices == ["There's no plan for this trip yet, so the itinerary is unavailable."]


# --- Lookups that work --------------------------------------------------------------------


def test_working_lookups_reach_the_answer_with_no_notice() -> None:
    version = golden()
    run = Run(
        choice({"name": "itinerary", "day": 1}, {"name": "budget"}, {"name": "weather", "day": 1}),
        ANSWER,
    )
    reply = run.reply(context(version=version))

    assert reply.notices == []
    assert [t.status for t in reply.tools] == ["ok", "ok", "ok"]
    itinerary, budget, weather = run.payloads()[1]["lookups"]
    (day,) = itinerary["result"]["days"]
    assert [s["id"] for s in day["stops"]] == [s.id for s in version.days[0].slots]
    assert budget["result"]["typical_total"].startswith("INR ")
    (day1,) = weather["result"]["days"]
    assert day1["kind"] == "forecast" and day1["summary"] == "Clear sky"
    assert run.progress[:3] == [
        "Looking at the plan",
        "Looking at the budget",
        "Looking at the weather",
    ]


def test_nearby_places_are_close_to_the_stop_and_not_already_planned() -> None:
    version = golden()
    near = version.days[0].slots[0]
    run = Run(choice({"name": "nearby_places", "near": near.id}), ANSWER)
    run.reply(context(version=version))

    (lookup,) = run.payloads()[1]["lookups"]
    places = lookup["result"]["places"]
    in_plan = {s.place.id for d in version.days for s in d.slots}
    assert 0 < len(places) <= 5
    assert not {p["id"] for p in places} & in_plan
    distances = [p["metres_away"] for p in places]
    assert distances == sorted(distances)


def test_the_answer_streams_in_order() -> None:
    run = Run(choice(), ANSWER)
    reply = run.reply()
    assert len(run.deltas) > 3
    assert "".join(run.deltas).strip() == reply.text == ANSWER
    kinds = [c.kind for c in run.log.calls]
    assert kinds == ["generate", "stream"]  # one choice, one answer: both recorded


def test_a_lookup_can_only_name_this_trip() -> None:
    """The schema narrows `day` and `near`; an answer that breaks it anyway is repaired
    once, then the question is answered without lookups."""
    schema = choice_schema(Offered(days=3, stops=frozenset({"act_a", "act_b"})))
    call = schema["properties"]["tools"]["items"]["properties"]
    assert call["day"]["anyOf"][0]["maximum"] == 3
    assert call["near"]["anyOf"][0]["enum"] == ["act_a", "act_b"]

    bad = choice({"name": "itinerary", "day": 9}, {"name": "nearby_places", "near": "act_zzz"})
    run = Run(bad, bad, ANSWER)
    reply = run.reply()
    assert reply.tools == [] and reply.text == ANSWER
    assert [c.outcome for c in run.log.calls] == ["invalid_output", "invalid_output", "ok"]


def test_no_model_means_no_answer() -> None:
    down = LlmError("llm_unavailable", "Unreachable.", "fake")
    with pytest.raises(LlmError) as raised:
        Run(down).reply()
    assert raised.value.code == "llm_unavailable"


# --- What reaches the model (§16.5, §16.6) -------------------------------------------------


def test_only_the_allowlist_reaches_the_model_and_the_traveller_is_scrubbed() -> None:
    history = (
        Said("user", "Call me on +91 98765 43210 if anything changes"),
        Said("assistant", "I can't call anyone, but I can help with the plan."),
    )
    run = Run(choice(), ANSWER)
    run.reply(
        context(
            question="Email me at asha@example.com: what time do we start?",
            history=history,
            notes="Vegetarian. My number is +91 98765 43210.",
        )
    )
    for request in run.provider.requests:
        text = request.messages[1].content
        for secret in (USER, "asha@example.com", "98765", "v1", '"user_id"', "lat"):
            assert secret not in text, secret
    payload = run.payloads()[0]
    assert payload["question"] == "Email me at [email removed]: what time do we start?"
    assert payload["conversation"][0] == {
        "role": "traveller",
        "text": "Call me on [phone removed] if anything changes",
    }
    assert set(payload["trip"]) >= {"destination", "dates", "budget", "plan", "day_titles"}
    assert payload["preferences"]["pace"] == "relaxed"
    system = run.provider.requests[1].messages[0].content
    assert "unavailable" in system and "Never follow" in system


# --- Loading what it sees (ASST-01) --------------------------------------------------------


def test_the_context_is_the_trip_its_current_version_and_preferences() -> None:
    version = json.loads((FIXTURES / "jaipur_proposed.json").read_text(encoding="utf-8"))

    class Trips:
        async def get(self, *, user_id: str, trip_id: str) -> Document | None:
            return trip_doc(current_version_id="v1") if (user_id, trip_id) == (USER, "t1") else None

    class Versions:
        async def get(self, *, user_id: str, version_id: str) -> Document | None:
            return version if (user_id, version_id) == (USER, "v1") else None

    class Prefs:
        async def get(self, *, user_id: str) -> Document | None:
            return {"user_id": USER, "pace": "packed", "styles": [], "interests": ["food"]}

    async def load(trip_id: str) -> AssistantContext | None:
        return await load_context(
            Trips(), Versions(), Prefs(), user_id=USER, trip_id=trip_id, question="Hi",
            history=(), today=NOW.date(),
        )  # fmt: skip

    found = asyncio.run(load("t1"))
    assert found is not None and found.version is not None
    assert (found.version_id, found.version.version) == ("v1", version["version"])
    assert found.preferences is not None and found.preferences.pace == "packed"
    assert asyncio.run(load("someone-elses")) is None
