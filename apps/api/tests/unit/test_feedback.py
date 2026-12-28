"""T-306 check: a rating is stored with its target (PERS-01, §11.1, §12.2).

Thumbs up or down on a stop, a whole plan or an assistant reply, with a reason from
its own closed set. Through the real routes and service, with in-memory versions,
chats and ratings; tests/integration/test_feedback_mongodb.py runs the repository on
MongoDB.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.core.db import Document
from app.modules.assistant.repository import get_conversation_repo
from app.modules.auth.tokens import Role, create_access_token
from app.modules.feedback.repository import get_feedback_repo, target_key
from app.modules.itinerary.repository import get_version_repo
from tests.unit.assistant_fakes import FakeChat
from tests.unit.feedback_fakes import FakeRatings

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("f" * 64))
FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"
URL = "/api/v1/feedback"
ALICE, BOB = "a" * 24, "b" * 24
TRIP, VERSION = "c" * 24, "d" * 24
REPLY, QUESTION, FAILED = "e" * 24, "f" * 24, "0" * 24
START = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class FakeVersions:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        doc = self.docs.get(version_id)
        return doc if doc is not None and doc["user_id"] == user_id else None


def golden() -> Document:
    doc: Document = json.loads((FIXTURES / "jaipur_proposed.json").read_text(encoding="utf-8"))
    doc["days"][0]["slots"][0]["place"]["kind"] = "fort"  # recorded since T-306
    return {**doc, "user_id": ALICE, "trip_id": TRIP}


def said(id_: str, role: str, **over: Any) -> dict[str, Any]:
    return {"id": id_, "role": role, "text": "…", "created_at": START, **over}


@pytest.fixture
def ratings() -> FakeRatings:
    return FakeRatings()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def client(app: FastAPI, ratings: FakeRatings, clock: Clock) -> TestClient:
    versions, chat = FakeVersions(), FakeChat()
    versions.docs[VERSION] = golden()
    chat.docs[(ALICE, TRIP)] = {
        "user_id": ALICE,
        "trip_id": TRIP,
        "messages": [
            said(QUESTION, "user"),
            said(REPLY, "assistant"),
            said(FAILED, "assistant", failed=True),
        ],
    }
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_version_repo] = lambda: versions
    app.dependency_overrides[get_conversation_repo] = lambda: chat
    app.dependency_overrides[get_feedback_repo] = lambda: ratings
    app.dependency_overrides[get_clock] = lambda: clock
    return TestClient(app)


def auth(user_id: str = ALICE, role: Role = "user") -> dict[str, str]:
    token = create_access_token(
        user_id=user_id, role=role, settings=SETTINGS, now=datetime.now(UTC)
    )
    return {"Authorization": f"Bearer {token}"}


STOP = {"type": "activity", "id": "act_01", "version_id": VERSION}
PLAN = {"type": "itinerary", "id": VERSION}
ANSWER = {"type": "assistant_reply", "id": REPLY, "trip_id": TRIP}


def rate(client: TestClient, target: dict[str, Any], rating: str, **more: Any) -> Any:
    who = more.pop("user", ALICE)
    role = more.pop("role", "user")
    body = {"target": target, "rating": rating, **more}
    return client.post(URL, json=body, headers=auth(who, role))


def test_a_rating_is_stored_with_its_target(client: TestClient, ratings: FakeRatings) -> None:
    response = rate(client, STOP, "down", reason="too_far")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target"] == STOP
    assert body["trip_id"] == TRIP
    assert (body["rating"], body["reason"]) == ("down", "too_far")
    # What the place was, kept with the rating: the plan may change or be deleted.
    assert body["place"] == {"id": "osm:way/1001", "name": "Amber Fort", "kind": "fort"}
    (stored,) = ratings.of(ALICE)
    assert stored["key"] == f"activity:{VERSION}:act_01"
    assert stored["target"] == STOP and stored["rating"] == "down" and stored["reason"] == "too_far"
    assert stored["created_at"] == stored["updated_at"] == START


def test_rating_the_same_thing_again_replaces_the_rating(
    client: TestClient, ratings: FakeRatings, clock: Clock
) -> None:
    first = rate(client, STOP, "up", reason="my_interest").json()
    clock.now = START + timedelta(minutes=5)
    second = rate(client, STOP, "down").json()

    (stored,) = ratings.of(ALICE)
    assert second["id"] == first["id"]
    assert (stored["rating"], stored["reason"]) == ("down", None)  # the whole rating replaced
    assert (stored["created_at"], stored["updated_at"]) == (START, clock.now)


def test_a_plan_and_an_assistant_reply_are_stored_with_their_targets(
    client: TestClient, ratings: FakeRatings
) -> None:
    plan = rate(client, PLAN, "up", reason="good_value")
    answer = rate(client, ANSWER, "down", reason="wrong_information")

    assert plan.status_code == answer.status_code == 200, (plan.text, answer.text)
    rated = plan.json()
    assert (rated["target"], rated["trip_id"], rated["place"]) == (PLAN, TRIP, None)
    assert (answer.json()["target"], answer.json()["trip_id"]) == (ANSWER, TRIP)
    keys = sorted(doc["key"] for doc in ratings.of(ALICE))
    assert keys == [f"assistant_reply:{TRIP}:{REPLY}", f"itinerary:{VERSION}"]


def test_the_same_stop_id_in_two_versions_is_two_targets() -> None:
    one = target_key({"type": "activity", "id": "act_01", "version_id": "v1"})
    two = target_key({"type": "activity", "id": "act_01", "version_id": "v2"})
    assert one != two


@pytest.mark.parametrize(
    ("target", "rating", "reason"),
    [
        (ANSWER, "down", "too_far"),  # not a reason for a reply
        (STOP, "down", "helpful"),  # a reason for a thumbs up, on a thumbs down
        (PLAN, "up", "too_rushed"),
        (STOP, "down", "it was bad"),  # no typed reasons
    ],
)
def test_a_reason_must_be_one_of_the_targets_own(
    client: TestClient, ratings: FakeRatings, target: dict[str, Any], rating: str, reason: str
) -> None:
    response = rate(client, target, rating, reason=reason)
    assert response.status_code == 422, response.text
    assert ratings.docs == {}


@pytest.mark.parametrize(
    "body",
    [
        {"target": {"type": "activity", "id": "act_01"}, "rating": "up"},  # no version
        {"target": {"type": "itinerary", "id": VERSION, "version_id": VERSION}, "rating": "up"},
        {"target": {"type": "trip", "id": TRIP}, "rating": "up"},
        {"target": PLAN, "rating": "meh"},
        {"target": PLAN, "rating": "up", "note": "loved it"},
        {"target": {"type": "itinerary", "id": "../" + VERSION}, "rating": "up"},
    ],
)
def test_a_malformed_rating_is_refused(
    client: TestClient, ratings: FakeRatings, body: dict[str, Any]
) -> None:
    response = client.post(URL, json=body, headers=auth())
    assert response.status_code == 422, response.text
    assert ratings.docs == {}


def error_of(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_another_users_stop_plan_or_reply_answers_as_a_missing_one(
    client: TestClient, ratings: FakeRatings
) -> None:
    missing = "9" * 24
    for theirs, absent, code in [
        (STOP, {**STOP, "version_id": missing}, "version_not_found"),
        (PLAN, {**PLAN, "id": missing}, "version_not_found"),
        (ANSWER, {**ANSWER, "trip_id": missing}, "message_not_found"),
    ]:
        assert error_of(rate(client, theirs, "up", user=BOB)) == (404, code)
        assert error_of(rate(client, absent, "up", user=BOB)) == (404, code)
    assert ratings.docs == {}


def test_only_a_stop_in_the_version_or_an_answer_in_the_chat_can_be_rated(
    client: TestClient, ratings: FakeRatings
) -> None:
    assert error_of(rate(client, {**STOP, "id": "act_99"}, "up")) == (404, "activity_not_found")
    # The traveller's own question, and a reply that failed, are not answers to rate.
    for message in (QUESTION, FAILED, "1" * 24):
        target = {**ANSWER, "id": message}
        assert error_of(rate(client, target, "up")) == (404, "message_not_found")
    assert ratings.docs == {}


def test_the_demo_cannot_rate(client: TestClient, ratings: FakeRatings) -> None:
    response = rate(client, PLAN, "up", user=ALICE, role="demo")
    assert error_of(response) == (403, "demo_read_only")
    assert ratings.docs == {}


def test_ratings_are_listed_newest_first_by_trip_and_kind(
    client: TestClient, ratings: FakeRatings, clock: Clock
) -> None:
    rate(client, STOP, "up")
    clock.now = START + timedelta(minutes=1)
    rate(client, ANSWER, "up", reason="helpful")
    clock.now = START + timedelta(minutes=2)
    rate(client, PLAN, "down", reason="too_rushed")

    listed = client.get(URL, headers=auth()).json()["items"]
    kinds = [item["target"]["type"] for item in listed]
    assert kinds == ["itinerary", "assistant_reply", "activity"]
    of_trip = client.get(URL, params={"trip_id": TRIP}, headers=auth()).json()["items"]
    assert len(of_trip) == 3
    other = client.get(URL, params={"trip_id": "9" * 24}, headers=auth()).json()["items"]
    assert other == []
    stops = client.get(URL, params={"type": "activity"}, headers=auth()).json()["items"]
    assert [item["target"] for item in stops] == [STOP]


def test_a_user_lists_only_their_own_ratings(client: TestClient) -> None:
    rate(client, STOP, "up")
    assert client.get(URL, headers=auth(BOB)).json() == {"items": []}
    assert client.get(URL, params={"type": "everything"}, headers=auth()).status_code == 422
