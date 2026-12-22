"""T-119: `POST /trips/{id}/generate` and `GET /jobs/{id}` (PLAN-01, PLAT-01, PLAT-06).

Check: a second request while a job is active → 409. (That the job survives an API
restart runs against real MongoDB in tests/integration/test_jobs_mongodb.py.)
"""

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
from app.modules.auth.tokens import create_access_token
from app.modules.destinations.repository import get_destination_repo
from app.modules.jobs.queue import get_job_queue
from app.modules.jobs.repository import get_job_repo
from app.modules.trips.repository import get_trip_repo
from tests.unit.job_fakes import FakeJobs, FakeQueue, FakeTrips

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("t" * 64))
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
def client(
    app: FastAPI,
    jobs: FakeJobs,
    trips: FakeTrips,
    queue: FakeQueue,
    limiter: MemoryRateLimiter,
    clock: Clock,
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
    yield TestClient(app)


def auth(user_id: str = ALICE) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role="user", settings=SETTINGS, now=datetime.now(UTC)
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
    assert second.json()["error"]["details"] == {"job_id": first}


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
