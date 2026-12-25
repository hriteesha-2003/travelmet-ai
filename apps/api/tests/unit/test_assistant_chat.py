"""T-303 (ASST-02, PLAT-09): asking the trip assistant, and the chat rate limit.

The check: tokens render progressively (the worker writes the answer as it comes,
tests/unit/test_assistant_worker.py; the browser shows it, apps/web) and 429 over the
limit. These are the endpoint's rules: the question is saved and its answer queued
as an `assistant` job; past 30 questions an hour, 429 with `Retry-After`.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_app_settings
from app.core.rate_limit import MemoryRateLimiter, get_rate_limiter
from app.modules.assistant.repository import get_conversation_repo
from app.modules.jobs.queue import get_assistant_queue
from app.modules.jobs.service import LOST_GRACE
from tests.unit.assistant_fakes import FakeChat
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeQueue, FakeTrips
from tests.unit.test_generation_api import (  # noqa: F401
    ALICE,
    BOB,
    NOW,
    SETTINGS,
    Clock,
    DownLimiter,
    auth,
    clock,
    error_code,
    events,
    generate,
    jobs,
    limiter,
    queue,
    trips,
)
from tests.unit.test_generation_api import client as jobs_client  # noqa: F401

QUESTION = "Is the City Palace open on Monday morning?"


@pytest.fixture
def chat() -> FakeChat:
    return FakeChat()


@pytest.fixture
def client(
    jobs_client: TestClient,  # noqa: F811
    app: FastAPI,
    chat: FakeChat,
    queue: FakeQueue,  # noqa: F811
) -> Iterator[TestClient]:
    app.dependency_overrides[get_conversation_repo] = lambda: chat
    app.dependency_overrides[get_assistant_queue] = lambda: queue
    yield jobs_client


def ask(client: TestClient, trip_id: str, text: str = QUESTION, user_id: str = ALICE) -> Any:
    return client.post(
        f"/api/v1/trips/{trip_id}/assistant/messages", json={"text": text}, headers=auth(user_id)
    )


def answered(jobs: FakeJobs, response: Any) -> None:  # noqa: F811
    """The worker's part, done: the trip is free for the next question."""
    jobs.docs[response.json()["job_id"]]["status"] = "succeeded"


def with_settings(app: FastAPI, **over: Any) -> None:
    settings = SETTINGS.model_copy(update=over)
    app.state.settings = settings
    app.dependency_overrides[get_app_settings] = lambda: settings


# --- Accepted -------------------------------------------------------------------------------


def test_a_question_is_saved_and_its_answer_queued(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    queue: FakeQueue,  # noqa: F811
    events: FakeEvents,  # noqa: F811
    chat: FakeChat,
) -> None:
    trip_id = trips.add(ALICE, status="in_review", current_version_id="v1")
    response = ask(client, trip_id, f"  {QUESTION}  ")
    assert response.status_code == 202, response.text

    body = response.json()
    job_id, message = body["job_id"], body["message"]
    assert (message["role"], message["text"], message["job_id"]) == ("user", QUESTION, job_id)
    assert chat.messages(ALICE, trip_id)[0]["id"] == message["id"]
    job = jobs.docs[job_id]
    assert (job["type"], job["status"], job["message_id"]) == ("assistant", "queued", message["id"])
    assert queue.answers == [(job_id, ALICE)] and queue.enqueued == []
    assert events.types(job_id) == ["job.queued"]
    # Asking never changes the trip, and the trip lists no planning job.
    assert trips.docs[trip_id]["status"] == "in_review"


# --- The T-303 check: 429 over the limit (PLAT-09) ------------------------------------------


def test_the_31st_question_in_an_hour_is_429_with_retry_after(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    clock: Clock,  # noqa: F811
    chat: FakeChat,
) -> None:
    trip_id = trips.add(ALICE)
    for minute in range(30):
        response = ask(client, trip_id)
        assert response.status_code == 202, (minute, response.text)
        answered(jobs, response)
        clock.advance(minutes=1)

    over = ask(client, trip_id)
    assert over.status_code == 429
    assert error_code(over) == "rate_limited"
    # The first question was 30 minutes ago: it leaves the hour 30 minutes from now.
    assert over.headers["Retry-After"] == "1800"
    assert over.json()["error"]["details"] == {"retry_after_s": 1800}
    assert over.json()["error"]["message"] == "You can ask the assistant again in 30 minutes."
    assert len(chat.messages(ALICE, trip_id)) == 30  # the refused question isn't saved
    assert len(jobs.docs) == 30

    clock.advance(minutes=30)
    assert ask(client, trip_id).status_code == 202


def test_the_limit_is_per_user_across_their_trips(
    client: TestClient,
    app: FastAPI,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
) -> None:
    with_settings(app, chat_limit=2)
    first, second = trips.add(ALICE), trips.add(ALICE)
    answered(jobs, ask(client, first))
    answered(jobs, ask(client, second))
    assert ask(client, first).status_code == 429
    assert ask(client, trips.add(BOB), user_id=BOB).status_code == 202


def test_refused_questions_use_no_slot(
    client: TestClient,
    app: FastAPI,
    trips: FakeTrips,  # noqa: F811
    limiter: MemoryRateLimiter,  # noqa: F811
) -> None:
    hers = trips.add(ALICE)
    assert ask(client, hers, user_id=BOB).status_code == 404  # not Bob's
    assert ask(client, hers).status_code == 202
    assert ask(client, hers).status_code == 409  # still answering
    assert ask(client, hers, "   ").status_code == 422
    assert len(limiter.hits.get(f"chat:{ALICE}", [])) == 1
    assert limiter.hits.get(f"chat:{BOB}", []) == []


def test_rate_limit_store_down_is_503(
    client: TestClient,
    app: FastAPI,
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    app.dependency_overrides[get_rate_limiter] = lambda: DownLimiter()
    trip_id = trips.add(ALICE)
    response = ask(client, trip_id)
    assert (response.status_code, error_code(response)) == (503, "service_unavailable")
    assert chat.messages(ALICE, trip_id) == []


# --- One job at a time per trip -------------------------------------------------------------


def test_asking_while_a_plan_is_made_is_409_naming_the_job(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    trip_id = trips.add(ALICE)
    planning = generate(client, trip_id).json()["job_id"]
    response = ask(client, trip_id)
    assert (response.status_code, error_code(response)) == (409, "job_active")
    assert response.json()["error"]["details"] == {"job_id": planning, "type": "generate"}
    assert chat.messages(ALICE, trip_id) == []


def test_planning_while_the_assistant_answers_is_409_saying_so(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
) -> None:
    trip_id = trips.add(ALICE)
    answering = ask(client, trip_id).json()["job_id"]
    response = generate(client, trip_id)
    assert (response.status_code, error_code(response)) == (409, "job_active")
    error = response.json()["error"]
    assert error["details"] == {"job_id": answering, "type": "assistant"}
    assert "assistant is still answering" in error["message"]
    assert trips.docs[trip_id]["status"] == "draft"  # the refused plan changed nothing


def test_an_answer_cant_be_cancelled(client: TestClient, trips: FakeTrips) -> None:  # noqa: F811
    job_id = ask(client, trips.add(ALICE)).json()["job_id"]
    response = client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth())
    assert (response.status_code, error_code(response)) == (409, "job_not_cancellable")
    assert response.json()["error"]["message"] == "An answer can't be stopped part-way."


def test_a_lost_answer_is_settled_and_the_next_question_goes_ahead(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    queue: FakeQueue,  # noqa: F811
    events: FakeEvents,  # noqa: F811
    clock: Clock,  # noqa: F811
) -> None:
    trip_id = trips.add(ALICE, status="in_review")
    lost = ask(client, trip_id).json()["job_id"]
    queue.alive.discard(lost)  # no worker will ever answer it
    clock.advance(seconds=LOST_GRACE.total_seconds() + 1)

    assert ask(client, trip_id).status_code == 202
    assert jobs.docs[lost]["status"] == "failed"
    assert jobs.docs[lost]["error"] == {
        "code": "job_lost",
        "message": "The assistant stopped unexpectedly. Ask again.",
    }
    assert events.types(lost)[-1] == "job.failed"
    assert trips.docs[trip_id]["status"] == "in_review"  # an answer never moves the trip


# --- Refused --------------------------------------------------------------------------------


def test_someone_elses_trip_is_404(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    chat: FakeChat,
) -> None:
    hers = trips.add(ALICE)
    for trip_id in (hers, "not-an-id"):
        response = ask(client, trip_id, user_id=BOB)
        assert (response.status_code, error_code(response)) == (404, "trip_not_found")
    assert jobs.docs == {} and chat.docs == {}


def test_the_demo_cannot_ask_the_assistant(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    queue: FakeQueue,  # noqa: F811
    chat: FakeChat,
) -> None:
    trip_id = trips.add(ALICE)
    response = client.post(
        f"/api/v1/trips/{trip_id}/assistant/messages",
        json={"text": QUESTION},
        headers=auth(ALICE, role="demo"),
    )
    assert (response.status_code, error_code(response)) == (403, "demo_read_only")
    assert jobs.docs == {} and queue.answers == [] and chat.docs == {}


def test_with_live_demo_generation_the_demo_can_ask(
    client: TestClient,
    app: FastAPI,
    trips: FakeTrips,  # noqa: F811
) -> None:
    with_settings(app, demo_live_generation=True)
    response = client.post(
        f"/api/v1/trips/{trips.add(ALICE)}/assistant/messages",
        json={"text": QUESTION},
        headers=auth(ALICE, role="demo"),
    )
    assert response.status_code == 202, response.text


def test_a_cap_of_zero_switches_the_assistant_off(
    client: TestClient,
    app: FastAPI,
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    with_settings(app, llm_daily_generation_cap=0)
    trip_id = trips.add(ALICE)
    response = ask(client, trip_id)
    assert (response.status_code, error_code(response)) == (503, "assistant_off")
    assert chat.docs == {}


@pytest.mark.parametrize(
    "body",
    [{"text": ""}, {"text": "   "}, {"text": "x" * 1001}, {"text": QUESTION, "role": "assistant"}],
    ids=["empty", "blank", "too_long", "extra_field"],
)
def test_a_question_must_be_one_to_1000_characters(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    body: dict[str, Any],
) -> None:
    response = client.post(
        f"/api/v1/trips/{trips.add(ALICE)}/assistant/messages", json=body, headers=auth()
    )
    assert response.status_code == 422, response.text


def test_queue_down_is_503_and_takes_the_question_back(
    client: TestClient,
    trips: FakeTrips,  # noqa: F811
    jobs: FakeJobs,  # noqa: F811
    queue: FakeQueue,  # noqa: F811
    events: FakeEvents,  # noqa: F811
    limiter: MemoryRateLimiter,  # noqa: F811
    chat: FakeChat,
) -> None:
    queue.down = True
    trip_id = trips.add(ALICE, status="approved")
    response = ask(client, trip_id)
    assert (response.status_code, error_code(response)) == (503, "service_unavailable")
    assert chat.messages(ALICE, trip_id) == []  # no question left unanswered
    (job,) = jobs.docs.values()
    assert job["status"] == "failed" and events.types(str(job["_id"]))[-1] == "job.failed"
    assert limiter.hits[f"chat:{ALICE}"] == []  # the slot is given back
    assert trips.docs[trip_id]["status"] == "approved"


def test_signed_out_is_401(client: TestClient, trips: FakeTrips) -> None:  # noqa: F811
    response = client.post(
        f"/api/v1/trips/{trips.add(ALICE)}/assistant/messages", json={"text": QUESTION}
    )
    assert response.status_code == 401
