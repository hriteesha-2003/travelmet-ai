"""T-301 (ASST-06): the assistant's history, scoped per trip and user.

The check: history is scoped per trip and user. A user sees only their own chat about
their own trip; another user's trip answers 404, as a missing one (AUTH-04).
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.db import Document
from app.modules.assistant.repository import get_conversation_repo
from tests.unit.test_trips import ALICE, BOB, URL, FakeTrips, auth, jobs, trips, valid_body  # noqa: F401
from tests.unit.test_trips import client as trips_client  # noqa: F401

AT = datetime(2027, 1, 2, 9, 0, tzinfo=UTC)


class FakeConversations:
    """Keyed as the collection's unique index is: (user, trip)."""

    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], Document] = {}
        self.asked: list[tuple[str, str]] = []

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        self.asked.append((user_id, trip_id))
        return self.docs.get((user_id, trip_id))

    def said(self, user_id: str, trip_id: str, *texts: str) -> None:
        self.docs[(user_id, trip_id)] = {
            "user_id": user_id,
            "trip_id": trip_id,
            "updated_at": AT,
            "messages": [
                {"id": f"m{i}", "role": "user" if i % 2 == 0 else "assistant", "text": t,
                 "created_at": AT}
                for i, t in enumerate(texts)
            ],
        }  # fmt: skip


@pytest.fixture
def conversations() -> FakeConversations:
    return FakeConversations()


@pytest.fixture
def client(
    trips_client: TestClient,  # noqa: F811
    app: FastAPI,
    conversations: FakeConversations,
) -> Iterator[TestClient]:
    app.dependency_overrides[get_conversation_repo] = lambda: conversations
    yield trips_client


def a_trip(client: TestClient, user_id: str = ALICE) -> str:
    response = client.post(URL, json=valid_body(), headers=auth(user_id))
    assert response.status_code == 201, response.text
    trip_id: str = response.json()["id"]
    return trip_id


def history(client: TestClient, trip_id: str, user_id: str = ALICE) -> Any:
    return client.get(f"{URL}/{trip_id}/assistant/messages", headers=auth(user_id))


def test_a_trip_with_no_chat_has_an_empty_history(client: TestClient) -> None:
    trip_id = a_trip(client)
    response = history(client, trip_id)
    assert response.status_code == 200, response.text
    assert response.json() == {"trip_id": trip_id, "messages": [], "updated_at": None}


def test_the_history_is_the_trips_own_oldest_first(
    client: TestClient, conversations: FakeConversations
) -> None:
    first, second = a_trip(client), a_trip(client)
    conversations.said(ALICE, first, "Is the fort open on Monday?", "Yes, from 9:00.")
    conversations.said(ALICE, second, "Something else")

    body = history(client, first).json()
    assert [(m["role"], m["text"]) for m in body["messages"]] == [
        ("user", "Is the fort open on Monday?"),
        ("assistant", "Yes, from 9:00."),
    ]
    assert body["updated_at"] is not None


def test_history_is_scoped_per_trip_and_user(
    client: TestClient,
    conversations: FakeConversations,
    trips: FakeTrips,  # noqa: F811
) -> None:
    """The T-301 check."""
    hers = a_trip(client, ALICE)
    conversations.said(ALICE, hers, "Alice's question")
    # Bob's chat stored under Alice's trip id can't happen through the API, but even
    # so it is never Alice's: the lookup names the user.
    conversations.said(BOB, hers, "Bob's question")

    assert [m["text"] for m in history(client, hers).json()["messages"]] == ["Alice's question"]
    # Bob can't read Alice's trip's history: 404, as for a trip that doesn't exist.
    for trip_id in (hers, str(ObjectId()), "not-an-id"):
        response = history(client, trip_id, BOB)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "trip_not_found"
    # And nothing of Bob's was looked up for a trip that isn't his.
    assert all(user == ALICE for user, _ in conversations.asked)


def test_history_needs_sign_in(client: TestClient) -> None:
    trip_id = a_trip(client)
    assert client.get(f"{URL}/{trip_id}/assistant/messages").status_code == 401
