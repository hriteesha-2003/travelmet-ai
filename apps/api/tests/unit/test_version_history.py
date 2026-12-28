"""T-209 (S12, ITIN-06): the version history, and restore.

Check: a restore returns exactly the earlier state, as a new version. "What changed"
is worked out from the two plans (app/modules/itinerary/history.py).
"""

import copy
from collections.abc import Iterator
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.clock import get_clock
from app.core.config import get_app_settings
from app.core.db import Document
from app.core.rate_limit import MemoryRateLimiter, get_rate_limiter
from app.modules.auth.repository import get_user_repository
from app.modules.destinations.repository import get_destination_repo
from app.modules.itinerary.history import changes, summaries
from app.modules.itinerary.repository import get_version_repo
from app.modules.itinerary.schemas import VersionRead
from app.modules.jobs.events import get_event_store
from app.modules.jobs.queue import get_job_queue
from app.modules.jobs.repository import get_job_repo
from app.modules.trips.repository import get_trip_repo
from tests.unit.job_fakes import FakeEvents, FakeJobs, FakeQueue
from tests.unit.test_generation_api import SETTINGS, FakeDestinations, FakeUsers, auth, error_code
from tests.unit.test_versioning import ASHA, NOW, RAVI, FakeTrips, FakeVersions


class Versions(FakeVersions):
    async def list_for_trip(self, *, user_id: str, trip_id: str) -> list[Document]:
        mine = [d for d in self.docs.values() if (d["user_id"], d["trip_id"]) == (user_id, trip_id)]
        return sorted((copy.deepcopy(d) for d in mine), key=lambda d: -d["version"])


@pytest.fixture
def store() -> Versions:
    return Versions()


@pytest.fixture
def trip() -> FakeTrips:
    return FakeTrips()


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def client(app: FastAPI, store: Versions, trip: FakeTrips, jobs: FakeJobs) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_version_repo] = lambda: store
    app.dependency_overrides[get_trip_repo] = lambda: trip
    app.dependency_overrides[get_job_repo] = lambda: jobs
    app.dependency_overrides[get_job_queue] = lambda: FakeQueue()
    app.dependency_overrides[get_event_store] = lambda: FakeEvents()
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations()
    app.dependency_overrides[get_rate_limiter] = lambda: MemoryRateLimiter()
    yield TestClient(app)


def restore(client: TestClient, version_id: str, user_id: str = ASHA, **who: Any) -> Any:
    return client.post(f"/api/v1/versions/{version_id}/restore", headers=auth(user_id, **who))


def history(client: TestClient) -> list[dict[str, Any]]:
    response = client.get("/api/v1/trips/t1/versions", headers=auth(ASHA))
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def two_versions(store: Versions, trip: FakeTrips) -> tuple[str, str]:
    """An approved version 1 and, current, a version 2 that dropped day 1's first stop."""
    first = store.add(status="approved")
    second = store.add(version=2)
    doc = store.docs[second]
    doc["days"][0]["slots"].pop(0)
    doc["budget"]["typical_minor"] -= 50_000
    doc["derived_from"] = {"version_id": first, "version": 1}
    doc["created_from"] = "edit"
    trip.trip.update(current_version_id=second, approved_version_id=first)
    return first, second


# --- What changed -------------------------------------------------------------------------


def test_each_version_says_what_it_changed(
    client: TestClient, store: Versions, trip: FakeTrips
) -> None:
    first, second = two_versions(store, trip)

    newest, oldest = history(client)

    assert (newest["id"], newest["created_from"]) == (second, "edit")
    assert newest["derived_from"] == {"version_id": first, "version": 1}
    assert newest["changes"] == {
        "compared_with": 1,
        "days_changed": [1],
        "stops_added": 0,
        "stops_removed": 1,
        "typical_delta_minor": -50_000,
    }
    assert newest["stops"] == oldest["stops"] - 1
    assert newest["currency"] == oldest["currency"] and newest["typical_minor"] is not None
    assert oldest["changes"] is None  # the first plan


def test_a_move_between_days_is_a_change_of_both_days_but_no_stop_added() -> None:
    stop = {"place": {"id": "p1"}, "start": "09:00"}
    a = {"version": 1, "days": [{"day": 1, "slots": [stop]}, {"day": 2, "slots": []}]}
    b = {"version": 2, "days": [{"day": 1, "slots": []}, {"day": 2, "slots": [stop]}]}
    found = changes(b, a)
    assert (found.days_changed, found.stops_added, found.stops_removed) == ([1, 2], 0, 0)
    assert found.typical_delta_minor is None  # neither has a budget


def test_costs_in_different_currencies_are_not_compared() -> None:
    a = {"version": 1, "budget": {"typical_minor": 100, "currency": "INR"}, "days": []}
    b = {"version": 2, "budget": {"typical_minor": 90, "currency": "EUR"}, "days": []}
    assert changes(b, a).typical_delta_minor is None


def test_a_version_without_a_parent_link_is_compared_with_the_one_before() -> None:
    docs: list[Document] = [
        {"_id": ObjectId(), "version": n, "status": "proposed", "days": [], "issues": []}
        for n in (1, 2)
    ]
    newest, oldest = summaries(docs)
    assert newest.changes is not None and newest.changes.compared_with == 1
    assert oldest.changes is None


# --- Restore ------------------------------------------------------------------------------


def test_a_restore_returns_exactly_the_earlier_plan_as_a_new_version(
    client: TestClient, store: Versions, trip: FakeTrips
) -> None:
    """The T-209 check."""
    first, second = two_versions(store, trip)

    response = restore(client, first)

    assert response.status_code == 201, response.text
    restored = VersionRead.model_validate(response.json())
    earlier = VersionRead.model_validate(
        {**{k: v for k, v in store.docs[first].items() if k != "_id"}, "id": first}
    )
    assert (restored.version, restored.created_from) == (3, "restore")
    assert restored.days == earlier.days
    assert restored.budget == earlier.budget
    assert restored.issues == earlier.issues and restored.fx == earlier.fx
    assert restored.derived_from is not None and restored.derived_from.version_id == first
    assert restored.status == "proposed" and restored.review is None
    assert trip.trip["current_version_id"] == restored.id
    assert trip.trip["status"] == "in_review"
    # Nothing earlier changed: the approved plan stays approved until this one is.
    assert store.docs[first]["status"] == "approved" and len(store.docs) == 3
    assert trip.trip["approved_version_id"] == first

    newest = history(client)[0]
    assert newest["changes"]["compared_with"] == 1
    assert (newest["changes"]["days_changed"], newest["changes"]["typical_delta_minor"]) == ([], 0)


def test_the_current_version_cannot_be_restored(
    client: TestClient, store: Versions, trip: FakeTrips
) -> None:
    _, second = two_versions(store, trip)
    response = restore(client, second)
    assert (response.status_code, error_code(response)) == (409, "version_is_current")


def test_nothing_is_restored_while_a_plan_is_being_made(
    client: TestClient, store: Versions, trip: FakeTrips
) -> None:
    first, _ = two_versions(store, trip)
    trip.trip["status"] = "planning"
    response = restore(client, first)
    assert (response.status_code, error_code(response)) == (409, "job_running")
    assert len(store.docs) == 2


def test_someone_elses_version_is_not_found(
    client: TestClient, store: Versions, trip: FakeTrips
) -> None:
    first, _ = two_versions(store, trip)
    response = restore(client, first, user_id=RAVI)
    assert (response.status_code, error_code(response)) == (404, "version_not_found")


def test_the_demo_cannot_restore(client: TestClient, store: Versions, trip: FakeTrips) -> None:
    first, _ = two_versions(store, trip)
    response = restore(client, first, role="demo")
    assert (response.status_code, error_code(response)) == (403, "demo_read_only")
    assert len(store.docs) == 2


def test_a_restored_version_can_be_reviewed(
    client: TestClient, store: Versions, trip: FakeTrips, jobs: FakeJobs
) -> None:
    """It has no generation thread: its review job gets a fresh one, and the worker
    applies the decision directly (the expired-thread path, §10.6)."""
    first, _ = two_versions(store, trip)
    restored = restore(client, first).json()["id"]

    response = client.post(
        f"/api/v1/versions/{restored}/review", json={"decision": "approve"}, headers=auth(ASHA)
    )

    assert response.status_code == 202, response.text
    job = jobs.docs[response.json()["job_id"]]
    assert job["thread_id"] == str(job["_id"])  # a fresh, empty thread
    assert job["version_id"] == restored
