"""T-119: `POST /trips/{id}/generate` and `GET /jobs/{id}` (PLAN-01, PLAT-01, PLAT-06).
T-120: the events they write, `GET /jobs/{id}?after=` and `GET /jobs/{id}/events`
(PLAN-07, PLAT-02).

Check: a second request while a job is active → 409. (That the job survives an API
restart runs against real MongoDB in tests/integration/test_jobs_mongodb.py.)
"""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.errors import DependencyDown
from app.core.rate_limit import Decision, MemoryRateLimiter, get_rate_limiter
from app.modules.auth.repository import UserRecord, get_user_repository
from app.modules.auth.tokens import Role, create_access_token
from app.modules.destinations.repository import get_destination_repo
from app.modules.jobs.events import get_event_store
from app.modules.jobs.queue import get_job_queue
from app.modules.jobs.repository import get_job_repo
from app.modules.jobs.schemas import EventType
from app.modules.trips.repository import get_trip_repo
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeQueue, FakeTrips

# A short poll so a stream waiting out its last moment ends in milliseconds.
SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("t" * 64), sse_poll_s=0.02)
ALICE, BOB = str(ObjectId()), str(ObjectId())
NOW = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class FakeUsers:
    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return UserRecord(id=user_id, name="A", email="a@x.test", password_hash="x", created_at=NOW)


class FakeDestinations:
    async def curated_names(self) -> list[tuple[str, str, str | None]]:
        return [("jaipur", "Jaipur", "India"), ("kolkata", "Kolkata", "India")]


class DownLimiter:
    async def hit(self, key: str, **_: Any) -> Decision:
        raise DependencyDown("redis down")

    async def release(self, key: str, token: str) -> None:
        raise AssertionError("nothing to release")


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def trips() -> FakeTrips:
    return FakeTrips()


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
def limiter() -> MemoryRateLimiter:
    return MemoryRateLimiter()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def events() -> FakeEvents:
    return FakeEvents()


@pytest.fixture
def client(
    app: FastAPI,
    jobs: FakeJobs,
    trips: FakeTrips,
    queue: FakeQueue,
    limiter: MemoryRateLimiter,
    clock: Clock,
    events: FakeEvents,
) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_job_repo] = lambda: jobs
    app.dependency_overrides[get_trip_repo] = lambda: trips
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations()
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_event_store] = lambda: events
    yield TestClient(app)


def auth(user_id: str = ALICE, role: Role = "user") -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role=role, settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


def generate(client: TestClient, trip_id: str, user_id: str = ALICE) -> Any:
    return client.post(f"/api/v1/trips/{trip_id}/generate", headers=auth(user_id))


def job(client: TestClient, job_id: str, user_id: str = ALICE) -> Any:
    return client.get(f"/api/v1/jobs/{job_id}", headers=auth(user_id))


def error_code(response: Any) -> str:
    code: str = response.json()["error"]["code"]
    return code


# --- Accepted ----------------------------------------------------------------------------


def test_generate_queues_a_job_and_returns_202(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, queue: FakeQueue
) -> None:
    trip_id = trips.add(ALICE)
    response = generate(client, trip_id)

    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    assert response.json() == {"job_id": job_id}
    assert queue.enqueued == [(job_id, ALICE)]
    stored = jobs.docs[job_id]
    assert (stored["status"], stored["type"], stored["attempts"]) == ("queued", "generate", 0)
    assert stored["thread_id"] == job_id and stored["trip_status_before"] == "draft"
    assert trips.docs[trip_id]["status"] == "planning"  # §11.2: generate sets planning


def test_the_demo_cannot_start_a_generation(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, queue: FakeQueue
) -> None:
    """T-131, §16.2: read-only, and live demo generation is off by default."""
    trip_id = trips.add(ALICE)

    response = client.post(f"/api/v1/trips/{trip_id}/generate", headers=auth(role="demo"))

    assert response.status_code == 403
    assert error_code(response) == "demo_read_only"
    assert (jobs.docs, queue.enqueued) == ({}, [])
    assert trips.docs[trip_id]["status"] == "draft"


def test_live_demo_generation_lets_the_demo_plan(
    app: FastAPI, client: TestClient, trips: FakeTrips, queue: FakeQueue
) -> None:
    live = SETTINGS.model_copy(update={"demo_live_generation": True})
    app.dependency_overrides[get_app_settings] = lambda: live
    trip_id = trips.add(ALICE)

    response = client.post(f"/api/v1/trips/{trip_id}/generate", headers=auth(role="demo"))

    assert response.status_code == 202, response.text
    assert len(queue.enqueued) == 1


def test_job_status_is_readable(client: TestClient, trips: FakeTrips) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    body = job(client, job_id).json()
    assert body["id"] == job_id
    assert (body["status"], body["attempts"], body["error"], body["result"]) == (
        "queued",
        0,
        None,
        None,
    )
    assert body["started_at"] is None and body["finished_at"] is None
    assert "thread_id" not in body and "user_id" not in body


@pytest.mark.parametrize("tier", ["curated", "map_only", "unchecked"])
def test_plannable_tiers_are_accepted(client: TestClient, trips: FakeTrips, tier: str) -> None:
    trip_id = trips.add(ALICE, destination={"name": "X", "tz": "Asia/Kolkata", "tier": tier})
    assert generate(client, trip_id).status_code == 202


# --- One active job per trip -------------------------------------------------------------


def test_second_request_is_409_with_the_active_job(client: TestClient, trips: FakeTrips) -> None:
    trip_id = trips.add(ALICE)
    first = generate(client, trip_id).json()["job_id"]
    second = generate(client, trip_id)
    assert second.status_code == 409
    assert error_code(second) == "job_active"
    assert second.json()["error"]["details"] == {"job_id": first, "type": "generate"}


def test_another_trip_can_be_planned_meanwhile(client: TestClient, trips: FakeTrips) -> None:
    generate(client, trips.add(ALICE))
    assert generate(client, trips.add(ALICE)).status_code == 202


def test_a_finished_job_does_not_block(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips
) -> None:
    trip_id = trips.add(ALICE)
    job_id = generate(client, trip_id).json()["job_id"]
    jobs.docs[job_id]["status"] = "failed"
    assert generate(client, trip_id).status_code == 202


# --- Refusals ----------------------------------------------------------------------------


def test_someone_elses_trip_is_404(client: TestClient, trips: FakeTrips) -> None:
    trip_id = trips.add(BOB)
    for target in (trip_id, "not-an-id", str(ObjectId())):
        response = generate(client, target)
        assert response.status_code == 404 and error_code(response) == "trip_not_found"


def test_someone_elses_job_is_404(client: TestClient, trips: FakeTrips) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    for user_id, target in ((BOB, job_id), (ALICE, "nope"), (ALICE, str(ObjectId()))):
        response = job(client, target, user_id)
        assert response.status_code == 404 and error_code(response) == "job_not_found"


def test_signed_out_is_401(client: TestClient, trips: FakeTrips) -> None:
    response = client.post(f"/api/v1/trips/{trips.add(ALICE)}/generate")
    assert response.status_code == 401
    assert client.get(f"/api/v1/jobs/{ObjectId()}").status_code == 401


def test_insufficient_coverage_is_409_and_starts_nothing(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, limiter: MemoryRateLimiter
) -> None:
    trip_id = trips.add(
        ALICE, destination={"name": "Malari", "tz": "Asia/Kolkata", "tier": "insufficient"}
    )
    response = generate(client, trip_id)
    assert response.status_code == 409 and error_code(response) == "coverage_insufficient"
    assert [d["slug"] for d in response.json()["error"]["details"]["supported"]] == [
        "jaipur",
        "kolkata",
    ]
    assert queue.enqueued == [] and limiter.hits == {}
    assert trips.docs[trip_id]["status"] == "draft"


def test_a_trip_that_already_started_is_409(client: TestClient, trips: FakeTrips) -> None:
    # 3 Jan 10:00 UTC is 15:30 in Kolkata: a trip starting 2 Jan has begun.
    response = generate(client, trips.add(ALICE, start_date="2027-01-02"))
    assert response.status_code == 409 and error_code(response) == "trip_invalid"
    assert generate(client, trips.add(ALICE, start_date="2027-01-03")).status_code == 202


# --- Rate limit (PLAT-06: 5 per user per hour) -------------------------------------------


def test_sixth_generation_in_an_hour_is_429_with_retry_after(
    client: TestClient, trips: FakeTrips, clock: Clock
) -> None:
    for _ in range(5):
        assert generate(client, trips.add(ALICE)).status_code == 202
        clock.advance(minutes=1)
    response = generate(client, trips.add(ALICE))  # 5 minutes after the first

    assert response.status_code == 429 and error_code(response) == "rate_limited"
    assert response.headers["Retry-After"] == "3300"  # the first leaves the window at 60 min
    assert response.json()["error"]["message"] == "You can plan again in 55 minutes."
    assert response.json()["error"]["details"] == {"retry_after_s": 3300}

    clock.advance(minutes=55)
    assert generate(client, trips.add(ALICE)).status_code == 202


def test_the_limit_is_per_user(client: TestClient, trips: FakeTrips) -> None:
    for _ in range(5):
        generate(client, trips.add(ALICE))
    assert generate(client, trips.add(ALICE)).status_code == 429
    assert generate(client, trips.add(BOB), BOB).status_code == 202


def test_refused_requests_use_no_slot(client: TestClient, trips: FakeTrips) -> None:
    busy = trips.add(ALICE)
    generate(client, busy)
    for _ in range(10):
        assert generate(client, busy).status_code == 409
    for _ in range(4):  # 1 used, 4 left
        assert generate(client, trips.add(ALICE)).status_code == 202
    assert generate(client, trips.add(ALICE)).status_code == 429


def test_rate_limit_store_down_is_503(app: FastAPI, client: TestClient, trips: FakeTrips) -> None:
    app.dependency_overrides[get_rate_limiter] = lambda: DownLimiter()
    trip_id = trips.add(ALICE)
    response = generate(client, trip_id)
    assert response.status_code == 503 and error_code(response) == "service_unavailable"
    assert trips.docs[trip_id]["status"] == "draft"


# --- The server's daily cap (§20.1, §20.3, K11; T-409) ----------------------------------


def with_cap(app: FastAPI, cap: int | None) -> None:
    capped = SETTINGS.model_copy(update={"llm_daily_generation_cap": cap})
    app.dependency_overrides[get_app_settings] = lambda: capped


def test_a_cap_of_zero_switches_planning_off(
    app: FastAPI, client: TestClient, jobs: FakeJobs, trips: FakeTrips, limiter: MemoryRateLimiter
) -> None:
    with_cap(app, 0)
    trip_id = trips.add(ALICE)

    response = generate(client, trip_id)

    assert response.status_code == 503 and error_code(response) == "generation_off"
    assert (
        response.json()["error"]["message"] == "Planning new trips is switched off on this server."
    )
    assert jobs.docs == {} and trips.docs[trip_id]["status"] == "draft"
    assert all(not hits for hits in limiter.hits.values())  # nobody's hourly slot was used


def test_the_daily_cap_counts_every_user_and_says_when(
    app: FastAPI, client: TestClient, trips: FakeTrips, clock: Clock, limiter: MemoryRateLimiter
) -> None:
    with_cap(app, 2)
    assert generate(client, trips.add(ALICE)).status_code == 202
    clock.advance(minutes=90)
    assert generate(client, trips.add(BOB), BOB).status_code == 202
    clock.advance(minutes=30)  # 2 hours after the first plan

    response = generate(client, trips.add(ALICE))

    assert response.status_code == 429 and error_code(response) == "rate_limited"
    assert response.headers["Retry-After"] == str(22 * 3600)  # the first leaves the 24 h window
    assert response.json()["error"]["message"] == (
        "This server's daily planning limit is reached. You can plan again in 22 hours."
    )
    # Her first plan left the hour long ago; the refused request's slot came back too.
    assert limiter.hits["generate:" + ALICE] == []

    clock.advance(hours=22)
    assert generate(client, trips.add(ALICE)).status_code == 202


def test_with_no_cap_only_the_hourly_limit_applies(
    app: FastAPI, client: TestClient, trips: FakeTrips, limiter: MemoryRateLimiter
) -> None:
    with_cap(app, None)
    for user in (ALICE, BOB):
        for _ in range(5):
            assert generate(client, trips.add(user), user).status_code == 202
    assert "generate:all" not in limiter.hits


def test_a_refused_job_gives_back_its_daily_slot(
    app: FastAPI, client: TestClient, trips: FakeTrips, queue: FakeQueue
) -> None:
    with_cap(app, 1)
    queue.down = True
    assert generate(client, trips.add(ALICE)).status_code == 503
    queue.down = False
    assert generate(client, trips.add(ALICE)).status_code == 202  # the cap's one slot was free


def test_an_empty_cap_setting_means_no_cap() -> None:
    empty = Settings.model_validate({"app_env": "test", "llm_daily_generation_cap": ""})
    assert empty.llm_daily_generation_cap is None
    with pytest.raises(ValueError):
        Settings(app_env="test", llm_daily_generation_cap=-1)


# --- Queue down: never a job no worker will run ------------------------------------------


def test_queue_down_is_503_and_leaves_nothing_running(
    client: TestClient,
    jobs: FakeJobs,
    trips: FakeTrips,
    queue: FakeQueue,
    limiter: MemoryRateLimiter,
) -> None:
    trip_id = trips.add(ALICE)
    queue.down = True
    response = generate(client, trip_id)

    assert response.status_code == 503 and error_code(response) == "service_unavailable"
    [stored] = jobs.docs.values()
    assert stored["status"] == "failed" and stored["error"]["code"] == "service_unavailable"
    assert trips.docs[trip_id]["status"] == "draft"
    assert all(not hits for hits in limiter.hits.values())  # the slot was given back

    queue.down = False
    assert generate(client, trip_id).status_code == 202


# --- Lost jobs (API died before queueing, or arq gave up) --------------------------------


def test_a_lost_job_is_failed_and_replaced(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock
) -> None:
    trip_id = trips.add(ALICE)
    lost = generate(client, trip_id).json()["job_id"]
    queue.alive.discard(lost)
    clock.advance(minutes=2)

    response = generate(client, trip_id)
    assert response.status_code == 202
    assert response.json()["job_id"] != lost
    old = job(client, lost).json()
    assert old["status"] == "failed"
    assert old["error"] == {
        "code": "job_lost",
        "message": "Planning stopped unexpectedly. Try again.",
    }
    assert trips.docs[trip_id]["status"] == "planning"  # for the new job


def test_a_young_job_is_never_called_lost(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock
) -> None:
    trip_id = trips.add(ALICE)
    first = generate(client, trip_id).json()["job_id"]
    queue.alive.discard(first)  # e.g. saved but not queued yet
    clock.advance(seconds=10)
    assert generate(client, trip_id).status_code == 409


def test_reading_a_lost_job_settles_it(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock
) -> None:
    trip_id = trips.add(ALICE)
    job_id = generate(client, trip_id).json()["job_id"]
    queue.alive.discard(job_id)
    clock.advance(minutes=5)
    body = job(client, job_id).json()
    assert body["status"] == "failed" and body["error"]["code"] == "job_lost"
    assert body["finished_at"] is not None
    assert trips.docs[trip_id]["status"] == "draft"


def test_while_the_queue_is_down_a_job_reads_as_it_is(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    queue.down = True
    clock.advance(minutes=5)
    response = job(client, job_id)
    assert response.status_code == 200 and response.json()["status"] == "queued"


# --- T-120: events, polling and the stream -----------------------------------------------


def stream(
    client: TestClient, job_id: str, user_id: str = ALICE, last_event_id: str | None = None
) -> Any:
    headers = auth(user_id)
    if last_event_id is not None:
        headers["Last-Event-ID"] = last_event_id
    return client.get(f"/api/v1/jobs/{job_id}/events", headers=headers)


def frames(body: str) -> list[dict[str, str]]:
    """An SSE body as one dict of fields per frame; comments dropped."""
    parsed = []
    for block in body.split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if line and not line.startswith(":")
        )
        if fields:
            parsed.append(fields)
    return parsed


def ran(client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents) -> str:
    """A job that ran and failed: events 1-5, queued … failed."""
    job_id: str = generate(client, trips.add(ALICE)).json()["job_id"]
    steps: list[tuple[EventType, str | None]] = [
        ("job.started", None),
        ("node.started", "load_trip"),
        ("node.completed", "load_trip"),
    ]
    for type_, node in steps:
        asyncio.run(
            events.append(
                user_id=ALICE, job_id=job_id, type=type_, node=node, message=type_, now=NOW
            )
        )
    jobs.docs[job_id]["status"] = "failed"
    asyncio.run(
        events.append(
            user_id=ALICE,
            job_id=job_id,
            type="job.failed",
            message="Failed",
            data={"code": "x"},
            now=NOW,
        )
    )
    return job_id


def test_generate_writes_job_queued_before_it_queues(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, events: FakeEvents
) -> None:
    """NFR-002: progress shows at once. Seq 1 is always job.queued: a worker that starts
    straight away can't write job.started ahead of it."""
    at_enqueue: list[list[str]] = []
    enqueue = queue.enqueue_generation

    async def watched(*, job_id: str, user_id: str) -> None:
        at_enqueue.append(events.types(job_id))
        await enqueue(job_id=job_id, user_id=user_id)

    queue.enqueue_generation = watched  # type: ignore[method-assign]
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    assert at_enqueue == [["job.queued"]]
    [queued] = events.of(job_id)
    assert (queued.seq, queued.type, queued.message) == (1, "job.queued", "Queued for planning")


def test_queue_down_ends_the_job_with_job_failed(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, events: FakeEvents
) -> None:
    queue.down = True
    generate(client, trips.add(ALICE))
    [(_, failed)] = [row for row in events.rows if row[1].type == "job.failed"]
    assert failed.seq == 2 and failed.data == {"code": "service_unavailable"}
    assert failed.message == "The planner couldn't be reached."


def test_a_lost_job_ends_with_job_failed(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock, events: FakeEvents
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    queue.alive.discard(job_id)
    clock.advance(minutes=5)
    job(client, job_id)
    assert events.types(job_id) == ["job.queued", "job.failed"]
    assert events.of(job_id)[-1].data == {"code": "job_lost"}


def test_polling_returns_the_events_after_a_seq(
    client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents
) -> None:
    """The fallback when SSE fails (§13.1 step 2): every 3 s, `?after=` the last seq."""
    job_id = ran(client, trips, jobs, events)
    body = job(client, job_id).json()
    assert [e["seq"] for e in body["events"]] == [1, 2, 3, 4, 5]
    assert body["events"][0] == {
        "job_id": job_id,
        "seq": 1,
        "type": "job.queued",
        "node": None,
        "message": "Queued for planning",
        "data": {},
        "at": "2027-01-03T10:00:00Z",
    }
    later = client.get(f"/api/v1/jobs/{job_id}?after=3", headers=auth()).json()
    assert [e["seq"] for e in later["events"]] == [4, 5]
    assert client.get(f"/api/v1/jobs/{job_id}?after=5", headers=auth()).json()["events"] == []
    assert client.get(f"/api/v1/jobs/{job_id}?after=-1", headers=auth()).status_code == 422


def test_the_stream_replays_a_finished_job_and_ends(
    client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents
) -> None:
    job_id = ran(client, trips, jobs, events)
    response = stream(client, job_id)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"  # nginx sends each event at once

    first, *sent = frames(response.text)
    assert first == {"retry": "3000"}  # the browser reconnects after 3 s (§13.1)
    assert [(f["id"], f["event"]) for f in sent] == [
        ("1", "job.queued"),
        ("2", "job.started"),
        ("3", "node.started"),
        ("4", "node.completed"),
        ("5", "job.failed"),
    ]
    assert json.loads(sent[2]["data"])["node"] == "load_trip"
    assert json.loads(sent[-1]["data"])["data"] == {"code": "x"}


def test_last_event_id_resumes_right_after_it(
    client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents
) -> None:
    job_id = ran(client, trips, jobs, events)
    sent = frames(stream(client, job_id, last_event_id="3").text)
    assert [f["id"] for f in sent if "id" in f] == ["4", "5"]
    assert [f for f in frames(stream(client, job_id, last_event_id="5").text) if "id" in f] == []


@pytest.mark.parametrize("value", ["", "abc", "-4", "3.5"])
def test_an_unreadable_last_event_id_replays_everything(
    client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents, value: str
) -> None:
    job_id = ran(client, trips, jobs, events)
    sent = frames(stream(client, job_id, last_event_id=value).text)
    assert [f["id"] for f in sent if "id" in f] == ["1", "2", "3", "4", "5"]


def test_the_stream_settles_a_lost_job_and_ends(
    client: TestClient, trips: FakeTrips, queue: FakeQueue, clock: Clock
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    queue.alive.discard(job_id)
    clock.advance(minutes=5)
    _, *sent = frames(stream(client, job_id).text)
    assert [f["event"] for f in sent] == ["job.queued", "job.failed"]
    assert json.loads(sent[-1]["data"])["data"] == {"code": "job_lost"}


def test_a_job_from_before_events_streams_nothing_and_ends(
    client: TestClient, trips: FakeTrips, jobs: FakeJobs, events: FakeEvents
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    jobs.docs[job_id]["status"] = "failed"
    events.rows.clear()
    assert frames(stream(client, job_id).text) == [{"retry": "3000"}]


def test_someone_elses_stream_is_404_and_signed_out_is_401(
    client: TestClient, trips: FakeTrips
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    for target, user_id in [(job_id, BOB), (str(ObjectId()), ALICE), ("not-an-id", ALICE)]:
        response = stream(client, target, user_id)
        assert response.status_code == 404 and error_code(response) == "job_not_found"
    response = client.get(f"/api/v1/jobs/{job_id}/events")
    assert response.status_code == 401


# --- T-205: POST /trips/{id}/regenerate, scope "day" (§12.2, PLAN-09) -------------------
# The route queues a generation job carrying the trip's current version and the day;
# what the job does with them is in test_planning_regenerate.py.

VERSION = "6b2a6f81c31166ece3d7cf11"


def regenerate_day(client: TestClient, trip_id: str, body: Any, **who: Any) -> Any:
    return client.post(f"/api/v1/trips/{trip_id}/regenerate", json=body, headers=auth(**who))


def planned(trips: FakeTrips) -> str:
    return trips.add(ALICE, status="in_review", current_version_id=VERSION, days=3)


def test_a_day_is_queued_for_planning_again(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, queue: FakeQueue
) -> None:
    trip_id = planned(trips)
    response = regenerate_day(client, trip_id, {"scope": "day", "target": 2})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    stored = jobs.docs[job_id]
    assert stored["type"] == "regenerate"
    assert stored["regenerate"] == {"version_id": VERSION, "day": 2, "modifier": None}
    assert queue.enqueued == [(job_id, ALICE)]
    assert trips.docs[trip_id]["status"] == "planning"


def test_a_day_outside_the_trip_or_a_trip_with_no_plan_is_refused(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips
) -> None:
    trip_id = planned(trips)
    assert (
        error_code(regenerate_day(client, trip_id, {"scope": "day", "target": 4})) == "invalid_day"
    )
    bare = trips.add(ALICE, days=3)
    assert error_code(regenerate_day(client, bare, {"scope": "day", "target": 1})) == "no_plan_yet"
    bad = regenerate_day(client, trip_id, {"scope": "week", "target": 1})
    assert bad.status_code == 422
    assert jobs.docs == {}


def test_someone_elses_trip_is_not_found(client: TestClient, trips: FakeTrips) -> None:
    trip_id = planned(trips)
    response = regenerate_day(client, trip_id, {"scope": "day", "target": 1}, user_id=BOB)
    assert response.status_code == 404


def test_the_demo_cannot_regenerate(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, queue: FakeQueue
) -> None:
    """§16.2: a regeneration writes a version, so the demo can't, even with live demo
    generation switched on."""
    trip_id = planned(trips)
    response = regenerate_day(client, trip_id, {"scope": "day", "target": 1}, role="demo")
    assert response.status_code == 403
    assert error_code(response) == "demo_read_only"
    assert (jobs.docs, queue.enqueued) == ({}, [])


# --- T-208: cancel (PLAN-10, §13.4) ------------------------------------------------------


def cancel(client: TestClient, job_id: str, **who: Any) -> Any:
    return client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth(**who))


def test_a_queued_job_is_cancelled_at_once(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, events: FakeEvents
) -> None:
    trip_id = trips.add(ALICE)
    job_id = generate(client, trip_id).json()["job_id"]

    response = cancel(client, job_id)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["error"] == {"code": "job_cancelled", "message": "Planning cancelled"}
    assert trips.docs[trip_id]["status"] == "draft"  # back where it was
    last = job(client, job_id).json()["events"][-1]
    assert (last["type"], last["message"]) == ("job.cancelled", "Planning cancelled")
    # The trip can be planned again straight away.
    assert generate(client, trip_id).status_code == 202


def test_a_running_job_is_flagged_for_its_worker(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips
) -> None:
    trip_id = trips.add(ALICE)
    job_id = generate(client, trip_id).json()["job_id"]
    jobs.docs[job_id]["status"] = "running"

    body = cancel(client, job_id).json()

    assert (body["status"], body["cancel_requested"]) == ("running", True)
    assert trips.docs[trip_id]["status"] == "planning"  # the worker settles it
    assert asyncio.run(jobs.cancel_requested(user_id=ALICE, job_id=job_id))


def test_cancelling_a_finished_job_changes_nothing(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, events: FakeEvents
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    jobs.docs[job_id].update(status="succeeded", result={"version_id": VERSION})
    before = len(job(client, job_id).json()["events"])

    body = cancel(client, job_id).json()

    assert (body["status"], body["cancel_requested"]) == ("succeeded", False)
    assert len(job(client, job_id).json()["events"]) == before


def test_a_review_decision_cannot_be_cancelled(client: TestClient, jobs: FakeJobs) -> None:
    job_id, now = str(ObjectId()), datetime.now(UTC)
    jobs.docs[job_id] = {
        "_id": ObjectId(job_id), "user_id": ALICE, "trip_id": "t1", "type": "resume_review",
        "status": "running", "attempts": 1, "created_at": now, "updated_at": now,
    }  # fmt: skip
    response = cancel(client, job_id)
    assert response.status_code == 409
    assert error_code(response) == "job_not_cancellable"
    assert jobs.docs[job_id]["status"] == "running"


def test_someone_elses_job_cannot_be_cancelled(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips
) -> None:
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    response = cancel(client, job_id, user_id=BOB)
    assert response.status_code == 404
    assert error_code(response) == "job_not_found"
    assert jobs.docs[job_id]["status"] == "queued"


def test_the_demo_cannot_cancel_a_job(client: TestClient, jobs: FakeJobs, trips: FakeTrips) -> None:
    """§16.2: every visitor shares the demo, so one can't stop another's plan."""
    job_id = generate(client, trips.add(ALICE)).json()["job_id"]
    response = cancel(client, job_id, role="demo")
    assert response.status_code == 403
    assert error_code(response) == "demo_read_only"
    assert jobs.docs[job_id]["status"] == "queued"


def test_a_long_trip_saved_while_on_is_not_planned_while_off(
    client: TestClient, trips: FakeTrips
) -> None:
    """T-215 (TRIP-10): with long trips off, a 10-day trip saved earlier isn't planned."""
    trip_id = trips.add(ALICE, days=10)
    response = generate(client, trip_id)
    assert response.status_code == 409
    assert error_code(response) == "trip_invalid"
    assert "longer than 7 days" in response.json()["error"]["message"]
