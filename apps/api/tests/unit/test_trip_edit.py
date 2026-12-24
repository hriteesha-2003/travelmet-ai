"""T-210: editing a trip (TRIP-05) and deleting it (TRIP-06), through the API.

Editing changes only the fields sent, with the rules a new trip has; changing what a
plan was made from (destination, dates, travellers, budget) sets `out_of_date`.
Deleting answers 204; what it removes is tested in test_trip_deletion.py.
"""

import asyncio
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.db import Document
from app.modules.destinations.repository import CuratedArea, get_destination_repo
from app.modules.trips.deletion import get_trip_deletion
from tests.unit.job_fakes import FakeJobs
from tests.unit.test_trips import (
    ALICE,
    BOB,
    URL,
    FakeDestinations,
    FakeTrips,
    auth,
    field_errors,
    valid_body,
)
from tests.unit.test_trips import client as trips_client  # noqa: F401  (the app, wired)


class EditableTrips(FakeTrips):
    async def update(
        self, *, user_id: str, trip_id: str, changes: Document, now: datetime
    ) -> Document | None:
        doc = await self.get(user_id=user_id, trip_id=trip_id)
        if doc is None or doc["status"] == "planning":
            return None
        doc.update({**changes, "updated_at": now})
        return dict(doc)


class FakeDeletion:
    def __init__(self, trips: FakeTrips, jobs: FakeJobs) -> None:
        self.trips, self.jobs = trips, jobs
        self.deleted: list[str] = []

    async def has_active_job(self, *, user_id: str, trip_id: str) -> bool:
        return await self.jobs.active_for_trip(user_id=user_id, trip_id=trip_id) is not None

    async def delete_trip(self, *, user_id: str, trip_id: str) -> dict[str, int]:
        self.deleted.append(trip_id)
        self.trips.docs.pop(ObjectId(trip_id))
        return {"trips": 1}


@pytest.fixture
def trips() -> EditableTrips:
    return EditableTrips()


@pytest.fixture
def jobs() -> FakeJobs:
    return FakeJobs()


@pytest.fixture
def deletion(trips: EditableTrips, jobs: FakeJobs) -> FakeDeletion:
    return FakeDeletion(trips, jobs)


@pytest.fixture
def client(trips_client: TestClient, app: FastAPI, deletion: FakeDeletion) -> Iterator[TestClient]:  # noqa: F811
    app.dependency_overrides[get_trip_deletion] = lambda: deletion
    yield trips_client


def made(client: TestClient, trips: EditableTrips, **stored: Any) -> str:
    trip_id: str = client.post(URL, json=valid_body(), headers=auth()).json()["id"]
    trips.docs[ObjectId(trip_id)].update(stored)
    return trip_id


def patch(client: TestClient, trip_id: str, body: Any, **who: Any) -> Any:
    return client.patch(f"{URL}/{trip_id}", json=body, headers=auth(**who))


# --- Edit ----------------------------------------------------------------------------------


def test_only_the_fields_sent_change(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    response = patch(client, trip_id, {"pace": "relaxed", "notes": "  "})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["pace"], body["notes"], body["style"]) == ("relaxed", None, "cultural")
    assert body["out_of_date"] is False  # no plan yet, and pace isn't a plan input


@pytest.mark.parametrize(
    "change",
    [
        {"start_date": "2027-01-12"},
        {"days": 4},
        {"travellers": 3},
        {"budget": {"amount_minor": 3_000_000, "currency": "INR"}},
        {"destination": {**valid_body()["destination"], "name": "Amber", "lat": 26.98}},
    ],
)
def test_changing_what_a_plan_was_made_from_makes_it_out_of_date(
    client: TestClient, trips: EditableTrips, change: dict[str, Any]
) -> None:
    trip_id = made(client, trips, status="approved", current_version_id="v1")
    body = patch(client, trip_id, change).json()
    assert body["out_of_date"] is True
    assert body["status"] == "approved"  # the plan stays; the flag says it is stale


def test_the_same_value_or_another_field_keeps_the_plan_current(
    client: TestClient, trips: EditableTrips
) -> None:
    trip_id = made(client, trips, status="approved", current_version_id="v1")
    assert patch(client, trip_id, {"travellers": 2}).json()["out_of_date"] is False
    assert patch(client, trip_id, {"interests": ["food"]}).json()["out_of_date"] is False


def test_dates_move_together(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    assert patch(client, trip_id, {"days": 5}).json()["end_date"] == "2027-01-14"
    body = patch(client, trip_id, {"start_date": "2027-02-01"}).json()
    assert (body["start_date"], body["end_date"]) == ("2027-02-01", "2027-02-05")


def test_a_new_destination_is_resolved_again(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    new_york = {**valid_body()["destination"], "name": "New York", "lon": -74.0, "lat": 40.7,
                "country": "USA", "country_code": "us", "osm_id": None}  # fmt: skip
    body = patch(client, trip_id, {"destination": new_york}).json()
    assert (body["destination"]["name"], body["destination"]["tz"]) == (
        "New York",
        "America/New_York",
    )


def test_the_rules_of_a_new_trip_apply(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    past = patch(client, trip_id, {"start_date": "2026-12-01"})
    assert past.status_code == 422 and field_errors(past)["body.start_date"] == "date_in_past"
    assert patch(client, trip_id, {"days": 30}).status_code == 422
    assert patch(client, trip_id, {}).status_code == 422  # nothing to change
    assert patch(client, trip_id, {"days": None}).status_code == 422  # can't be cleared
    assert patch(client, trip_id, {"status": "approved"}).status_code == 422  # not editable


def test_nothing_changes_while_a_plan_is_being_made(
    client: TestClient, trips: EditableTrips
) -> None:
    trip_id = made(client, trips, status="planning")
    response = patch(client, trip_id, {"days": 4})
    assert (response.status_code, response.json()["error"]["code"]) == (409, "job_running")
    assert trips.docs[ObjectId(trip_id)]["days"] == 3


def test_someone_elses_trip_is_not_found(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    response = patch(client, trip_id, {"days": 4}, user_id=BOB)
    assert (response.status_code, response.json()["error"]["code"]) == (404, "trip_not_found")


def test_the_demo_cannot_edit_a_trip(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips)
    response = patch(client, trip_id, {"days": 4}, role="demo")
    assert (response.status_code, response.json()["error"]["code"]) == (403, "demo_read_only")
    assert trips.docs[ObjectId(trip_id)]["days"] == 3


# --- Delete --------------------------------------------------------------------------------


def delete(client: TestClient, trip_id: str, **who: Any) -> Any:
    return client.delete(f"{URL}/{trip_id}", headers=auth(**who))


def test_a_trip_is_deleted(
    client: TestClient, trips: EditableTrips, deletion: FakeDeletion
) -> None:
    trip_id = made(client, trips)
    response = delete(client, trip_id)
    assert response.status_code == 204 and response.content == b""
    assert deletion.deleted == [trip_id]
    assert client.get(f"{URL}/{trip_id}", headers=auth()).status_code == 404


def test_a_trip_being_planned_is_not_deleted(
    client: TestClient, trips: EditableTrips, jobs: FakeJobs, deletion: FakeDeletion
) -> None:
    trip_id = made(client, trips)
    asyncio.run(jobs.insert({"user_id": ALICE, "trip_id": trip_id, "type": "generate",
                             "status": "running"}))  # fmt: skip
    response = delete(client, trip_id)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "job_running")
    assert deletion.deleted == []


def test_someone_elses_trip_cannot_be_deleted(
    client: TestClient, trips: EditableTrips, deletion: FakeDeletion
) -> None:
    trip_id = made(client, trips)
    assert delete(client, trip_id, user_id=BOB).status_code == 404
    assert deletion.deleted == []


def test_the_demo_cannot_delete_a_trip(
    client: TestClient, trips: EditableTrips, deletion: FakeDeletion
) -> None:
    trip_id = made(client, trips)
    response = delete(client, trip_id, role="demo")
    assert (response.status_code, response.json()["error"]["code"]) == (403, "demo_read_only")
    assert deletion.deleted == []


# --- T-214 (TRIP-09): the traveller's own cost estimates -----------------------------------

THEIRS = {
    "stay_per_night_minor": 300_000,
    "food_per_person_day_minor": 80_000,
    "transport_per_day_minor": 50_000,
}


def test_a_map_only_trip_keeps_their_estimates(client: TestClient) -> None:
    response = client.post(URL, json=valid_body(cost_assumptions=THEIRS), headers=auth())
    assert response.status_code == 201, response.text
    assert response.json()["cost_assumptions"] == THEIRS


def test_an_empty_or_negative_estimate_is_refused(client: TestClient) -> None:
    empty = client.post(URL, json=valid_body(cost_assumptions={}), headers=auth())
    assert "body.cost_assumptions" in field_errors(empty)
    negative = {"stay_per_night_minor": -1}
    response = client.post(URL, json=valid_body(cost_assumptions=negative), headers=auth())
    assert "body.cost_assumptions.stay_per_night_minor" in field_errors(response)


def test_a_curated_destination_refuses_them(app: FastAPI, client: TestClient) -> None:
    area = CuratedArea(slug="jaipur", country_code="IN", lat=26.9124, lon=75.7873, radius_km=10)
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations([area])

    response = client.post(URL, json=valid_body(cost_assumptions=THEIRS), headers=auth())

    assert field_errors(response) == {"body.cost_assumptions": "assumptions_not_needed"}


def test_changing_them_makes_the_plan_out_of_date(
    client: TestClient,
    trips: EditableTrips,
) -> None:
    trip_id = made(client, trips, current_version_id="v1")
    body = patch(client, trip_id, {"cost_assumptions": THEIRS}).json()
    assert body["cost_assumptions"] == THEIRS and body["out_of_date"] is True


def test_null_clears_them(client: TestClient, trips: EditableTrips) -> None:
    trip_id = made(client, trips, cost_assumptions=THEIRS)
    body = patch(client, trip_id, {"cost_assumptions": None}).json()
    assert body["cost_assumptions"] is None


def test_moving_to_a_curated_place_drops_them(
    app: FastAPI,
    client: TestClient,
    trips: EditableTrips,
) -> None:
    trip_id = made(client, trips, cost_assumptions=THEIRS)
    area = CuratedArea(slug="jaipur", country_code="IN", lat=26.9124, lon=75.7873, radius_km=10)
    app.dependency_overrides[get_destination_repo] = lambda: FakeDestinations([area])

    destination = valid_body()["destination"]
    body = patch(client, trip_id, {"destination": destination}).json()

    assert body["destination"]["tier"] == "curated"
    assert body["cost_assumptions"] is None
