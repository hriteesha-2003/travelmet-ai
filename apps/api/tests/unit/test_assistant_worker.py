"""T-303 (ASST-02): the worker writes the assistant's answer as it comes.

The check's first half, "tokens render progressively": the answer reaches the job's
events as `assistant.delta` pieces, in order, before `job.succeeded`, so the browser
can show each as it arrives (apps/web shows them). Then the reply is saved in the
chat with what was looked up and what was unavailable. A failure is said in the chat
in our words; the trip never changes.
"""

import asyncio
import copy
import json
from pathlib import Path
from typing import Any, cast

from bson import ObjectId

from app.assistant.graph import AssistantGraph
from app.assistant.tools import Tools
from app.core.db import Document
from app.llm.base import LlmError
from app.llm.calls import LlmClient, MemoryCallLog
from app.llm.fake import FakeProvider
from app.modules.assistant.repository import ConversationRepository
from app.modules.itinerary.repository import VersionRepository
from app.modules.jobs.events import EventStore
from app.modules.jobs.repository import JobRepository
from app.modules.trips.repository import TripRepository
from app.modules.users.preferences_repository import PreferencesRepository
from app.workers.assistant import MESSAGES, AssistantJobDeps, run_answer
from tests.unit.assistant_fakes import FakeChat
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeTrips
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
ANSWER = (
    "Yes: the City Palace opens at 9:30 every day, so a Monday morning visit works. "
    "Day 1 starts there at 10:00, which leaves time for breakfast nearby first."
)
NO_LOOKUPS = json.dumps({"tools": []})


class Versions:
    def __init__(self) -> None:
        doc = json.loads((FIXTURES / "jaipur_proposed.json").read_text(encoding="utf-8"))
        self.doc: Document = {**doc, "_id": ObjectId(), "user_id": USER}

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        return self.doc if (user_id, version_id) == (USER, "v1") else None


class NoPreferences:
    async def get(self, *, user_id: str) -> Document | None:
        return None


class Ticks:
    """A monotonic clock that moves `step` seconds each time it is read."""

    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class Setup:
    def __init__(
        self,
        *replies: str | LlmError,
        weather: Any = None,
        delta_chars: int = 24,
        ticks: float = 0.0,
        timeout_s: float = 30,
    ) -> None:
        self.provider = FakeProvider(list(replies))
        self.jobs, self.trips, self.events, self.chat = (
            FakeJobs(), FakeTrips(), FakeEvents(), FakeChat()
        )  # fmt: skip
        doc = trip_doc(status="in_review", current_version_id="v1")
        self.trip_id = str(doc["_id"])
        self.trips.docs[self.trip_id] = doc
        self.deps = AssistantJobDeps(  # the fakes stand in for the MongoDB repositories
            jobs=cast(JobRepository, self.jobs),
            trips=cast(TripRepository, self.trips),
            versions=cast(VersionRepository, Versions()),
            preferences=cast(PreferencesRepository, NoPreferences()),
            conversations=cast(ConversationRepository, self.chat),
            events=cast(EventStore, self.events),
            graph=AssistantGraph(),
            llm=LlmClient(self.provider, MemoryCallLog(), clock=lambda: NOW),
            tools=Tools(
                places=FakePlaces(),
                weather=weather or FakeWeather(),
                datasets=FakeDatasets(),
                default_radius_m=8000,
                clock=lambda: NOW,
            ),
            clock=lambda: NOW,
            timeout_s=timeout_s,
            delta_chars=delta_chars,
            monotonic=Ticks(ticks),
        )

    def asked(self, text: str = "Is the City Palace open on Monday?", **job: Any) -> str:
        """A question saved and its job queued, as the endpoint leaves them."""
        oid, message_id = ObjectId(), str(ObjectId())
        asyncio.run(
            self.chat.append(
                user_id=USER, trip_id=self.trip_id, now=NOW,
                messages=[{"id": message_id, "role": "user", "text": text, "created_at": NOW,
                           "job_id": str(oid), "tools": [], "notices": [], "failed": False}],
            )
        )  # fmt: skip
        asyncio.run(
            self.jobs.insert(
                {"_id": oid, "user_id": USER, "trip_id": self.trip_id, "type": "assistant",
                 "status": "queued", "thread_id": str(oid), "message_id": message_id,
                 "attempts": 0, "error": None, "result": None, "created_at": NOW,
                 "updated_at": NOW, **job}
            )
        )  # fmt: skip
        return str(oid)

    def run(self, job_id: str) -> dict[str, Any]:
        result: dict[str, Any] = asyncio.run(run_answer(self.deps, job_id=job_id, user_id=USER))
        return result

    def replies(self) -> list[dict[str, Any]]:
        return [m for m in self.chat.messages(USER, self.trip_id) if m["role"] == "assistant"]


# --- The T-303 check: the answer is written as it comes -------------------------------------


def test_the_answer_reaches_the_events_piece_by_piece_before_it_ends() -> None:
    setup = Setup(NO_LOOKUPS, ANSWER, delta_chars=24)
    job_id = setup.asked()
    assert setup.run(job_id)["outcome"] == "succeeded"

    events = setup.events.of(job_id)
    types = [e.type for e in events]
    deltas = [e for e in events if e.type == "assistant.delta"]
    assert len(deltas) >= 6  # ~150 characters in pieces of about 24
    assert "".join(e.data["text"] for e in deltas).strip() == ANSWER
    assert all(len(e.data["text"]) < 60 for e in deltas)  # never the whole answer at once
    assert types[0] == "job.started" and types[-1] == "job.succeeded"
    assert types.count("job.succeeded") == 1
    last_delta = max(i for i, t in enumerate(types) if t == "assistant.delta")
    assert last_delta < types.index("job.succeeded")
    seqs = [e.seq for e in events]
    assert seqs == sorted(seqs)


def test_slow_pieces_go_out_one_by_one() -> None:
    """With the model writing slowly, each piece is sent once the wait has passed:
    nothing sits in the buffer while the traveller waits."""
    setup = Setup(NO_LOOKUPS, "Yes, it opens at 9:30.", delta_chars=1000, ticks=1.0)
    job_id = setup.asked()
    setup.run(job_id)
    deltas = [e.data["text"] for e in setup.events.of(job_id) if e.type == "assistant.delta"]
    assert deltas == ["Yes, ", "it ", "opens ", "at ", "9:30."]


def test_the_reply_is_saved_with_its_lookups_and_the_job_names_it() -> None:
    lookups = json.dumps({"tools": [{"name": "itinerary", "day": 1}, {"name": "weather"}]})
    setup = Setup(lookups, ANSWER, weather=FakeWeather(all_unavailable(NOW.date(), 3)))
    job_id = setup.asked()
    result = setup.run(job_id)

    (reply,) = setup.replies()
    assert reply["text"] == ANSWER and reply["job_id"] == job_id and not reply["failed"]
    assert reply["tools"] == [
        {"name": "itinerary", "status": "ok"},
        {"name": "weather", "status": "unavailable"},
    ]
    assert reply["notices"] == [
        "The weather is unavailable right now: the weather service didn't answer."
    ]
    job = setup.jobs.docs[job_id]
    assert job["status"] == "succeeded"
    assert job["result"] == {"version_id": None, "message_id": reply["id"]}
    assert result == {"outcome": "succeeded", "message_id": reply["id"]}
    last = setup.events.of(job_id)[-1]
    assert last.data["message"]["id"] == reply["id"]
    assert last.data["message"]["notices"] == reply["notices"]
    progress = [e.message for e in setup.events.of(job_id) if e.type == "node.progress"]
    assert progress == ["Looking at the plan", "Looking at the weather", "Writing the answer"]
    assert setup.trips.docs[setup.trip_id]["status"] == "in_review"


def test_the_chat_so_far_reaches_the_model_without_failed_replies() -> None:
    setup = Setup(NO_LOOKUPS, ANSWER)
    asyncio.run(
        setup.chat.append(
            user_id=USER, trip_id=setup.trip_id, now=NOW,
            messages=[
                {"id": "m1", "role": "user", "text": "Where do we start on day 1?",
                 "created_at": NOW},
                {"id": "m2", "role": "assistant", "text": MESSAGES["llm_unavailable"],
                 "created_at": NOW, "failed": True},
            ],
        )
    )  # fmt: skip
    job_id = setup.asked("And is it open on Monday?")
    setup.run(job_id)
    payload = json.loads(setup.provider.requests[0].messages[1].content)
    assert payload["question"] == "And is it open on Monday?"
    assert payload["conversation"] == [{"role": "traveller", "text": "Where do we start on day 1?"}]


# --- Failures are said, in our words ---------------------------------------------------------


def test_a_model_that_doesnt_answer_is_said_in_the_chat() -> None:
    down = LlmError("llm_unavailable", "Unreachable.", "fake")
    setup = Setup(down)
    job_id = setup.asked()
    assert setup.run(job_id) == {"outcome": "failed", "code": "llm_unavailable"}

    (reply,) = setup.replies()
    assert reply["failed"] and reply["text"] == MESSAGES["llm_unavailable"]
    job = setup.jobs.docs[job_id]
    assert job["status"] == "failed" and job["error"]["code"] == "llm_unavailable"
    assert setup.events.types(job_id)[-1] == "job.failed"
    assert setup.trips.docs[setup.trip_id]["status"] == "in_review"


def test_a_rerun_after_a_crash_is_never_answered_twice() -> None:
    setup = Setup(NO_LOOKUPS, ANSWER)
    job_id = setup.asked(status="running", attempts=1)  # the crashed worker's claim
    assert setup.run(job_id) == {"outcome": "failed", "code": "job_lost"}
    assert setup.provider.requests == []  # no model call: the answer isn't written again
    (reply,) = setup.replies()
    assert reply["failed"] and reply["text"] == MESSAGES["job_lost"]
    assert "assistant.delta" not in setup.events.types(job_id)


def test_too_long_is_a_timeout_said_in_the_chat() -> None:
    class Stalled:
        async def for_dates(self, *_: Any, **__: Any) -> Any:
            await asyncio.sleep(5)

    setup = Setup(json.dumps({"tools": [{"name": "weather"}]}), ANSWER, weather=Stalled(),
                  timeout_s=0.05)  # fmt: skip
    job_id = setup.asked()
    assert setup.run(job_id) == {"outcome": "failed", "code": "job_timeout"}
    assert setup.replies()[0]["text"] == MESSAGES["job_timeout"]


def test_a_question_that_is_gone_ends_the_job_with_no_reply() -> None:
    setup = Setup(NO_LOOKUPS, ANSWER)
    job_id = setup.asked()
    setup.chat.docs.clear()
    assert setup.run(job_id) == {"outcome": "failed", "code": "question_missing"}
    assert setup.chat.docs == {}  # no chat made for it
    assert setup.provider.requests == []


def test_a_finished_job_is_skipped() -> None:
    setup = Setup(NO_LOOKUPS, ANSWER)
    job_id = setup.asked(status="succeeded")
    assert setup.run(job_id) == {"outcome": "skipped"}
    assert setup.events.of(job_id) == []


def test_a_proposed_change_is_saved_on_the_reply_and_changes_nothing() -> None:
    """T-304: the reply carries the change; only Apply makes it."""
    setup = Setup(
        json.dumps({"tools": [{"name": "propose_change"}]}),
        json.dumps({"changes": [{"action": "remove", "stop": "act_04"}]}),
        "I'd take Hawa Mahal out of day 2. Press Apply to make the change.",
    )
    plan = copy.deepcopy(cast(Versions, setup.deps.versions).doc)
    job_id = setup.asked("Take Hawa Mahal out, it's too crowded")
    setup.run(job_id)

    (reply,) = setup.replies()
    proposal = reply["proposal"]
    assert proposal["status"] == "proposed" and proposal["version_id"] == "v1"
    assert [c["summary"] for c in proposal["changes"]] == ["Remove Hawa Mahal from day 2"]
    assert {"name": "propose_change", "status": "ok"} in reply["tools"]
    assert cast(Versions, setup.deps.versions).doc == plan  # nothing written to the plan
    assert setup.trips.docs[setup.trip_id]["status"] == "in_review"
