"""T-408 check: a public link hides private data and edit controls (ITIN-07, ITIN-08,
S13, AC-25). The API half: what a link shows, that it is read-only and revocable, and
the calendar export. The web half (no edit controls) is apps/web SharedTripPage tests.
"""

import copy
import json
import re
from collections.abc import Iterator
from datetime import timedelta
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
from app.modules.sharing import ics
from app.modules.sharing.repository import get_share_repo
from app.modules.trips.repository import get_trip_repo
from tests.unit.planning_fakes import NOW, trip_doc
from tests.unit.test_generation_api import ALICE, BOB, SETTINGS, FakeUsers, auth, error_code

FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"
API = "/api/v1"
NOTE = "Door code 4417 at the guesthouse"  # a stop's note: the traveller's own
TRIP_NOTES = "Anniversary trip, keep it a surprise"
ORIGIN = "Flat 12, Park Street"
BUDGET = 4_321_000  # minor units, odd enough to find


class Trips:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        doc = self.docs.get(trip_id)
        return copy.deepcopy(doc) if doc and doc["user_id"] == user_id else None


class Versions:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        doc = self.docs.get(version_id)
        return copy.deepcopy(doc) if doc and doc["user_id"] == user_id else None


class Shares:
    """The shares collection, with its unique token and one link per trip."""

    def __init__(self) -> None:
        self.docs: list[Document] = []

    async def get_for(self, *, user_id: str, trip_id: str) -> Document | None:
        return next(
            (d for d in self.docs if d["user_id"] == user_id and d["trip_id"] == trip_id), None
        )

    async def create(self, *, user_id: str, trip_id: str, token: str, now: Any) -> Document:
        assert all(d["token"] != token for d in self.docs)
        doc = {"user_id": user_id, "trip_id": trip_id, "token": token, "created_at": now}
        self.docs.append(doc)
        return doc

    async def delete_for(self, *, user_id: str, trip_id: str) -> bool:
        before = len(self.docs)
        self.docs = [
            d for d in self.docs if not (d["user_id"] == user_id and d["trip_id"] == trip_id)
        ]
        return len(self.docs) < before

    async def find_token(self, token: str) -> Document | None:
        return next((d for d in self.docs if d["token"] == token), None)


class World:
    def __init__(self) -> None:
        self.trips, self.versions, self.shares = Trips(), Versions(), Shares()
        self.version_id = self.add_version()
        trip = trip_doc(
            user_id=ALICE,
            notes=TRIP_NOTES,
            origin=ORIGIN,
            budget={"amount_minor": BUDGET, "currency": "INR"},
            status="approved",
            approved_version_id=self.version_id,
            current_version_id=self.version_id,
        )
        self.trip_id = str(trip["_id"])
        self.trips.docs[self.trip_id] = trip
        for doc in self.versions.docs.values():
            doc["trip_id"] = self.trip_id

    def add_version(self, *, first_stop: str | None = None) -> str:
        doc: Document = json.loads((FIXTURES / "jaipur_proposed.json").read_text(encoding="utf-8"))
        vid = str(ObjectId())
        doc |= {
            "_id": ObjectId(vid),
            "user_id": ALICE,
            "trip_id": getattr(self, "trip_id", ""),
            "status": "approved",
        }
        doc["review"] = {"decision": "approve", "acknowledged_issues": False, "note": None,
                         "decided_at": NOW.isoformat(), "job_id": "j-review"}  # fmt: skip
        doc["days"][0]["slots"][0]["note"] = NOTE
        doc["days"][0]["slots"][0]["pinned"] = True
        if first_stop:
            doc["days"][0]["slots"][0]["place"]["name"]["value"] = first_stop
        self.versions.docs[vid] = doc
        return vid

    @property
    def trip(self) -> Document:
        return self.trips.docs[self.trip_id]


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def client(app: FastAPI, world: World) -> Iterator[TestClient]:
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_trip_repo] = lambda: world.trips
    app.dependency_overrides[get_version_repo] = lambda: world.versions
    app.dependency_overrides[get_share_repo] = lambda: world.shares
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    yield TestClient(app)


def share(client: TestClient, world: World, user: str = ALICE, **who: Any) -> Any:
    return client.post(f"{API}/trips/{world.trip_id}/share", headers=auth(user, **who))


def opened(client: TestClient, token: str) -> Any:
    return client.get(f"{API}/shared/{token}")  # no sign-in


def without_request_id(response: Any) -> Any:
    body = response.json()
    body["error"].pop("request_id", None)
    return body


def test_a_link_shows_the_approved_plan_and_nothing_private(
    client: TestClient, world: World
) -> None:
    made = share(client, world)
    assert made.status_code == 200, made.text
    token = made.json()["token"]
    assert re.fullmatch(r"[A-Za-z0-9_\-]{43}", token)

    response = opened(client, token)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "destination",
        "start_date",
        "end_date",
        "days",
        "travellers",
        "fx",
        "plan",
        "cost",
        "shared_at",
    }
    assert set(body["cost"]) == {"typical_minor", "low_minor", "high_minor", "currency",
                                 "per_person_minor", "unknown_items", "lines"}  # fmt: skip
    for private in (
        ALICE,
        world.trip_id,
        world.version_id,
        NOTE,
        TRIP_NOTES,
        ORIGIN,
        str(BUDGET),
        "4417",
    ):
        assert private not in response.text, private
    for field in ('"user_id"', '"trip_id"', '"remaining_minor"', '"utilisation"', '"issues"',
                  '"generation"', '"review"', '"budget"', '"interests"', '"origin"',
                  '"email"'):  # fmt: skip
        assert field not in response.text, field
    stops = [stop for day in body["plan"] for stop in day["slots"]]
    assert stops and all(stop["note"] is None and stop["pinned"] is False for stop in stops)
    approved = world.versions.docs[world.version_id]
    assert [s["id"] for s in stops] == [s["id"] for d in approved["days"] for s in d["slots"]]


def test_one_link_per_trip_until_sharing_stops(client: TestClient, world: World) -> None:
    token = share(client, world).json()["token"]
    assert share(client, world).json()["token"] == token  # asking again: the same link
    read = client.get(f"{API}/trips/{world.trip_id}/share", headers=auth(ALICE))
    assert read.json() == {"token": token, "created_at": NOW.isoformat().replace("+00:00", "Z")}

    stopped = client.delete(f"{API}/trips/{world.trip_id}/share", headers=auth(ALICE))
    assert stopped.status_code == 204
    assert opened(client, token).status_code == 404  # at once
    read = client.get(f"{API}/trips/{world.trip_id}/share", headers=auth(ALICE))
    assert read.json() == {"token": None, "created_at": None}
    assert (
        client.delete(f"{API}/trips/{world.trip_id}/share", headers=auth(ALICE)).status_code == 204
    )

    again = share(client, world).json()["token"]
    assert again != token and opened(client, again).status_code == 200


def test_there_is_nothing_to_share_before_a_plan_is_approved(
    client: TestClient, world: World
) -> None:
    world.trip["approved_version_id"] = None
    response = share(client, world)
    assert response.status_code == 409 and error_code(response) == "nothing_to_share"


def test_the_link_shows_the_plan_approved_now(client: TestClient, world: World) -> None:
    token = share(client, world).json()["token"]
    world.trip["approved_version_id"] = world.add_version(first_stop="Nahargarh Fort")
    first = opened(client, token).json()["plan"][0]["slots"][0]
    assert first["place"]["name"]["value"] == "Nahargarh Fort"


def test_every_link_that_leads_nowhere_looks_the_same(client: TestClient, world: World) -> None:
    token = share(client, world).json()["token"]
    answers = [opened(client, "not-a-token"), opened(client, "A" * 43)]
    world.trip["approved_version_id"] = None  # the trip has no approved plan any more
    answers.append(opened(client, token))
    world.trip["approved_version_id"] = world.version_id
    del world.trips.docs[world.trip_id]  # the trip was deleted
    answers.append(opened(client, token))
    assert {a.status_code for a in answers} == {404}
    assert error_code(answers[0]) == "share_not_found"
    assert all(without_request_id(a) == without_request_id(answers[0]) for a in answers)


def test_the_demo_cannot_share(client: TestClient, world: World) -> None:
    response = share(client, world, role="demo")
    assert response.status_code == 403 and error_code(response) == "demo_read_only"
    assert world.shares.docs == []


def test_the_demo_cannot_stop_sharing(client: TestClient, world: World) -> None:
    share(client, world)
    response = client.delete(f"{API}/trips/{world.trip_id}/share", headers=auth(ALICE, role="demo"))
    assert response.status_code == 403 and error_code(response) == "demo_read_only"
    assert len(world.shares.docs) == 1


def test_someone_elses_trip_answers_as_a_missing_one(client: TestClient, world: World) -> None:
    for method in ("POST", "GET", "DELETE"):
        response = client.request(method, f"{API}/trips/{world.trip_id}/share", headers=auth(BOB))
        assert response.status_code == 404 and error_code(response) == "trip_not_found", method
    response = client.get(f"{API}/versions/{world.version_id}/export.ics", headers=auth(BOB))
    assert response.status_code == 404 and error_code(response) == "version_not_found"
    assert world.shares.docs == []


def unfolded(body: str) -> list[str]:
    assert body.endswith("\r\n") and "\n" not in body.replace("\r\n", "")
    return body.replace("\r\n ", "").split("\r\n")[:-1]


def test_the_calendar_has_each_stop_at_its_time_in_utc(client: TestClient, world: World) -> None:
    version = world.versions.docs[world.version_id]
    first = version["days"][0]["slots"][0]
    first["place"]["name"]["value"] = "Amber Fort, Amer; Jaipur"
    unknown = version["days"][0]["slots"][1]
    unknown["duration_min"] = copy.deepcopy(unknown["cost"]) | {"value": None}  # no visit length

    response = client.get(f"{API}/versions/{world.version_id}/export.ics", headers=auth(ALICE))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/calendar")
    assert response.headers["content-disposition"] == 'attachment; filename="jaipur-2027-01-14.ics"'
    assert all(len(line.encode()) <= 75 for line in response.text.split("\r\n"))
    lines = unfolded(response.text)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    stops = [s for d in version["days"] for s in d["slots"]]
    assert lines.count("BEGIN:VEVENT") == len(stops)

    events = "\n".join(lines).split("BEGIN:VEVENT")[1:]
    # Jaipur is UTC+5:30: a 09:30 start is 04:00 UTC.
    day1 = version["days"][0]["date"].replace("-", "")
    assert f"DTSTART:{day1}T040000Z" in events[0]
    minutes = first["duration_min"]["value"]
    end = (NOW.replace(year=2000, hour=4, minute=0) + timedelta(minutes=minutes)).strftime("%H%M%S")
    assert f"DTEND:{day1}T{end}Z" in events[0]
    assert "SUMMARY:Amber Fort\\, Amer\\; Jaipur" in events[0]
    assert f"Your note: {NOTE}" in events[0]  # the owner's file carries the owner's note
    assert "DTEND" not in events[1]  # no visit length: no invented end


def test_long_lines_fold_without_splitting_a_character() -> None:
    line = "DESCRIPTION:" + "₹ हवा महल " * 20
    folded = ics._fold(line)
    parts = folded.split("\r\n ")
    assert len(parts) > 1 and all(
        len(p.encode()) <= (75 if i == 0 else 74) for i, p in enumerate(parts)
    )
    assert "".join(parts) == line
