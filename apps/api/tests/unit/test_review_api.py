"""T-130: `POST /versions/{vid}/review`, `GET /versions/{vid}`, `GET /trips/{id}/versions`
(§12.2, PLAN-13, ITIN-02, ITIN-03).

Check: approving a `needs_review` version needs the acknowledgement. The decision
itself is applied by the worker (test_planning_review.py).
"""

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.clock import get_clock
from app.core.config import get_app_settings
from app.core.db import Document
from app.modules.auth.repository import get_user_repository
from app.modules.itinerary.repository import get_version_repo
from app.modules.jobs.events import get_event_store
from app.modules.jobs.queue import get_job_queue
from app.modules.jobs.repository import get_job_repo
from app.modules.trips.repository import get_trip_repo
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeQueue, FakeTrips
from tests.unit.test_generation_api import ALICE, BOB, NOW, SETTINGS, FakeUsers, auth, error_code

# Golden fixtures, shared with the web app (T-127).
FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"
GENERATION_JOB = str(ObjectId())


class FakeVersionStore:
    """The versions collection's reads, on the golden fixtures."""

    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    def add(self, user_id: str, trip_id: str, *, status: str = "proposed", version: int = 1) -> str:
        name = "jaipur_needs_review.json" if status == "needs_review" else "jaipur_proposed.json"
        doc: Document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        oid = ObjectId()
        doc.update(_id=oid, user_id=user_id, trip_id=trip_id, version=version, status=status)
        doc["generation"]["job_id"] = GENERATION_JOB
        if status in ("approved", "rejected"):
            doc["review"] = {
                "decision": "approve" if status == "approved" else "reject",
                "decided_at": NOW.isoformat(),
                "job_id": "earlier",
            }
        self.docs[str(oid)] = doc
        return str(oid)

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        doc = self.docs.get(version_id)
        return copy.deepcopy(doc) if doc and doc["user_id"] == user_id else None

    async def list_for_trip(self, *, user_id: str, trip_id: str) -> list[Document]:
        mine = [d for d in self.docs.values() if (d["user_id"], d["trip_id"]) == (user_id, trip_id)]
        return sorted(mine, key=lambda d: -d["version"])


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def trips() -> FakeTrips:
    return FakeTrips()


@pytest.fixture
def versions() -> FakeVersionStore:
    return FakeVersionStore()


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
def events() -> FakeEvents:
    return FakeEvents()


@pytest.fixture
def client(
    app: FastAPI,
    jobs: FakeJobs,
    trips: FakeTrips,
    versions: FakeVersionStore,
    queue: FakeQueue,
    events: FakeEvents,
) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_job_repo] = lambda: jobs
    app.dependency_overrides[get_trip_repo] = lambda: trips
    app.dependency_overrides[get_version_repo] = lambda: versions
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    app.dependency_overrides[get_event_store] = lambda: events
    yield TestClient(app)


def planned(
    trips: FakeTrips, versions: FakeVersionStore, status: str = "proposed"
) -> tuple[str, str]:
    """A trip in review with one version: (trip id, version id)."""
    trip_id = trips.add(ALICE, status="in_review")
    version_id = versions.add(ALICE, trip_id, status=status)
    trips.docs[trip_id]["current_version_id"] = version_id
    return trip_id, version_id


def review(client: TestClient, version_id: str, user_id: str = ALICE, **body: Any) -> Any:
    return client.post(f"/api/v1/versions/{version_id}/review", json=body, headers=auth(user_id))


# --- Accepted ---------------------------------------------------------------------------


def test_approving_queues_a_review_job_on_the_generations_thread(
    client: TestClient,
    jobs: FakeJobs,
    trips: FakeTrips,
    versions: FakeVersionStore,
    queue: FakeQueue,
    events: FakeEvents,
) -> None:
    trip_id, version_id = planned(trips, versions)

    response = review(client, version_id, decision="approve", note="  Lovely  ")

    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = jobs.docs[job_id]
    assert (job["type"], job["status"], job["trip_id"]) == ("resume_review", "queued", trip_id)
    assert (job["thread_id"], job["version_id"]) == (GENERATION_JOB, version_id)
    assert job["review"] == {
        "decision": "approve",
        "note": "Lovely",
        "acknowledged_issues": False,
        "decided_at": NOW,
    }
    assert queue.reviews == [(job_id, ALICE)] and queue.enqueued == []
    assert [(e.type, e.message) for e in events.of(job_id)] == [
        ("job.queued", "Queued: approving your plan")
    ]
    # Nothing changes until the worker applies it.
    assert versions.docs[version_id]["status"] == "proposed"
    assert trips.docs[trip_id]["status"] == "in_review"


def test_the_demo_cannot_review(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    """T-131, §16.2: approving or rejecting is a write."""
    _, version_id = planned(trips, versions)

    for decision in ("approve", "reject"):
        response = client.post(
            f"/api/v1/versions/{version_id}/review",
            json={"decision": decision},
            headers=auth(role="demo"),
        )
        assert response.status_code == 403
        assert error_code(response) == "demo_read_only"
    assert jobs.docs == {}


def test_rejecting_queues_a_review_job(
    client: TestClient, jobs: FakeJobs, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions)
    response = review(client, version_id, decision="reject")
    assert response.status_code == 202
    assert jobs.docs[response.json()["job_id"]]["review"]["decision"] == "reject"


# --- The T-130 check: needs_review needs the acknowledgement (ITIN-03) --------------------


def test_approving_needs_review_without_the_acknowledgement_is_refused(
    client: TestClient,
    jobs: FakeJobs,
    trips: FakeTrips,
    versions: FakeVersionStore,
    queue: FakeQueue,
) -> None:
    _, version_id = planned(trips, versions, status="needs_review")

    refused = review(client, version_id, decision="approve")
    assert refused.status_code == 422
    assert error_code(refused) == "acknowledgement_required"
    assert "I understand these issues" in refused.json()["error"]["message"]
    assert jobs.docs == {} and queue.reviews == []

    accepted = review(client, version_id, decision="approve", acknowledge_issues=True)
    assert accepted.status_code == 202
    assert jobs.docs[accepted.json()["job_id"]]["review"]["acknowledged_issues"] is True


def test_rejecting_needs_review_needs_no_acknowledgement(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions, status="needs_review")
    assert review(client, version_id, decision="reject").status_code == 202


# --- Refused ----------------------------------------------------------------------------


def test_requesting_changes_is_not_available_yet(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions)
    response = review(client, version_id, decision="request_changes", note="More food")
    assert (response.status_code, error_code(response)) == (422, "decision_not_available")


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "maybe"},
        {},
        {"decision": "approve", "note": "x" * 501},
        {"decision": "approve", "extra": 1},
    ],
)
def test_a_bad_body_is_a_validation_error(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore, body: dict[str, Any]
) -> None:
    _, version_id = planned(trips, versions)
    response = review(client, version_id, **body)
    assert (response.status_code, error_code(response)) == (422, "validation_error")


def test_someone_elses_or_a_malformed_version_is_not_found(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions)
    for response in (
        review(client, version_id, user_id=BOB, decision="approve"),
        review(client, "not-an-id", decision="approve"),
    ):
        assert (response.status_code, error_code(response)) == (404, "version_not_found")


def test_a_version_already_reviewed_is_not_reviewable(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions, status="approved")
    response = review(client, version_id, decision="reject")
    assert (response.status_code, error_code(response)) == (409, "version_not_reviewable")
    assert response.json()["error"]["details"] == {"status": "approved"}


def test_only_the_newest_version_can_be_reviewed(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    trip_id, older = planned(trips, versions)
    trips.docs[trip_id]["current_version_id"] = versions.add(ALICE, trip_id, version=2)
    response = review(client, older, decision="approve")
    assert (response.status_code, error_code(response)) == (409, "version_not_current")


def test_a_second_review_while_one_runs_is_refused(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions)
    first = review(client, version_id, decision="approve")
    second = review(client, version_id, decision="reject")
    assert (second.status_code, error_code(second)) == (409, "job_active")
    assert second.json()["error"]["details"] == {"job_id": first.json()["job_id"]}


def test_with_the_queue_down_the_job_fails_and_nothing_changes(
    client: TestClient,
    jobs: FakeJobs,
    trips: FakeTrips,
    versions: FakeVersionStore,
    queue: FakeQueue,
) -> None:
    trip_id, version_id = planned(trips, versions)
    queue.down = True
    response = review(client, version_id, decision="approve")
    assert (response.status_code, error_code(response)) == (503, "service_unavailable")
    (job,) = jobs.docs.values()
    assert job["status"] == "failed"
    assert trips.docs[trip_id]["status"] == "in_review"


def test_review_needs_a_signed_in_user(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions)
    response = client.post(f"/api/v1/versions/{version_id}/review", json={"decision": "approve"})
    assert response.status_code == 401


# --- Reading versions -------------------------------------------------------------------


def test_a_version_is_read_by_its_owner(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    _, version_id = planned(trips, versions, status="needs_review")

    response = client.get(f"/api/v1/versions/{version_id}", headers=auth())

    assert response.status_code == 200
    body = response.json()
    assert (body["id"], body["status"], len(body["days"])) == (version_id, "needs_review", 3)
    assert any(i["severity"] == "critical" for i in body["issues"])
    other = client.get(f"/api/v1/versions/{version_id}", headers=auth(BOB))
    assert (other.status_code, error_code(other)) == (404, "version_not_found")


def test_a_trips_versions_are_listed_newest_first(
    client: TestClient, trips: FakeTrips, versions: FakeVersionStore
) -> None:
    trip_id, first = planned(trips, versions)
    second = versions.add(ALICE, trip_id, status="needs_review", version=2)

    response = client.get(f"/api/v1/trips/{trip_id}/versions", headers=auth())

    assert response.status_code == 200
    items = response.json()["items"]
    assert [(i["id"], i["version"], i["status"]) for i in items] == [
        (second, 2, "needs_review"),
        (first, 1, "proposed"),
    ]
    assert items[0]["issues"]["critical"] >= 1
    other = client.get(f"/api/v1/trips/{trip_id}/versions", headers=auth(BOB))
    assert (other.status_code, error_code(other)) == (404, "trip_not_found")
