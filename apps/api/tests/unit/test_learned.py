"""T-308 check: clearing what was learned removes its effect (PERS-03).

Ratings are made through the API, and planning reads the same store, so the test
follows a signal from the thumbs to the plan and back. GET /users/me/signals shows
what new plans use. DELETE /users/me/signals forgets it, and the next plan's
research is exactly as if nothing had been rated.
"""

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.clock import get_clock
from app.core.config import get_app_settings
from app.modules.assistant.repository import get_conversation_repo
from app.modules.feedback.repository import get_feedback_repo
from app.modules.itinerary.repository import get_version_repo
from tests.unit.assistant_fakes import FakeChat
from tests.unit.feedback_fakes import FakeRatings
from tests.unit.planning_fakes import World, trip_doc
from tests.unit.test_feedback import (
    ALICE,
    BOB,
    REPLY,
    SETTINGS,
    TRIP,
    VERSION,
    Clock,
    FakeVersions,
    auth,
    golden,
    said,
)
from tests.unit.test_signals import researched

URL = "/api/v1/users/me/signals"
PALACES = ("act_03", "act_04")  # City Palace and Hawa Mahal, day 2 of the golden plan


@pytest.fixture
def ratings() -> FakeRatings:
    return FakeRatings()


@pytest.fixture
def client(app: FastAPI, ratings: FakeRatings) -> TestClient:
    versions, chat = FakeVersions(), FakeChat()
    plan = golden()
    for day in plan["days"]:
        for stop in day["slots"]:
            if stop["id"] in PALACES:
                stop["place"]["kind"] = "palace"
    versions.docs[VERSION] = plan
    chat.docs[(ALICE, TRIP)] = {"user_id": ALICE, "trip_id": TRIP,
                                "messages": [said(REPLY, "assistant")]}  # fmt: skip
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_version_repo] = lambda: versions
    app.dependency_overrides[get_conversation_repo] = lambda: chat
    app.dependency_overrides[get_feedback_repo] = lambda: ratings
    app.dependency_overrides[get_clock] = lambda: Clock()
    return TestClient(app)


def rate(client: TestClient, target: dict[str, Any], rating: str, user: str = ALICE) -> None:
    response = client.post(
        "/api/v1/feedback", json={"target": target, "rating": rating}, headers=auth(user)
    )
    assert response.status_code == 200, response.text


def stop(activity_id: str) -> dict[str, str]:
    return {"type": "activity", "id": activity_id, "version_id": VERSION}


def plan_for(ratings: FakeRatings) -> list[tuple[str, float]]:
    """What research ranks for Alice's next plan, with her ratings."""
    _, found = researched(World(trip=trip_doc(user_id=ALICE), feedback=ratings))
    return [(c.id, c.score) for c in found]


def test_clearing_what_was_learned_removes_its_effect(
    client: TestClient, ratings: FakeRatings
) -> None:
    baseline = plan_for(FakeRatings())
    for activity_id in PALACES:
        rate(client, stop(activity_id), "down")

    shown = client.get(URL, headers=auth()).json()
    assert [(s["kind"], s["direction"]) for s in shown["learned"]] == [("palace", "less")]
    assert sorted(shown["learned"][0]["down"]) == ["City Palace", "Hawa Mahal"]
    assert plan_for(ratings) != baseline  # the signal is used

    cleared = client.delete(URL, headers=auth())
    assert cleared.status_code == 204, cleared.text

    assert client.get(URL, headers=auth()).json() == {"learned": [], "forming": [], "min_places": 2}
    assert plan_for(ratings) == baseline  # and its effect is gone


def test_clearing_keeps_ratings_of_plans_and_replies(
    client: TestClient, ratings: FakeRatings
) -> None:
    rate(client, stop("act_03"), "down")
    rate(client, {"type": "itinerary", "id": VERSION}, "up")
    rate(client, {"type": "assistant_reply", "id": REPLY, "trip_id": TRIP}, "up")

    assert client.delete(URL, headers=auth()).status_code == 204
    left = sorted(doc["target"]["type"] for doc in ratings.of(ALICE))
    assert left == ["assistant_reply", "itinerary"]


def test_one_place_so_far_is_shown_as_not_learned_yet(client: TestClient) -> None:
    rate(client, stop("act_03"), "down")
    shown = client.get(URL, headers=auth()).json()
    assert shown["learned"] == []
    assert [(s["kind"], s["direction"], s["down"]) for s in shown["forming"]] == [
        ("palace", None, ["City Palace"])
    ]


def test_the_demo_cannot_clear_what_was_learned(client: TestClient, ratings: FakeRatings) -> None:
    rate(client, stop("act_03"), "down")
    response = client.delete(URL, headers=auth(ALICE, "demo"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_read_only"
    assert len(ratings.of(ALICE)) == 1


def test_one_users_clear_leaves_anothers_ratings(client: TestClient, ratings: FakeRatings) -> None:
    for activity_id in PALACES:
        rate(client, stop(activity_id), "down")
    assert client.delete(URL, headers=auth(BOB)).status_code == 204
    assert len(ratings.of(ALICE)) == 2
    assert client.get(URL, headers=auth(BOB)).json()["learned"] == []
