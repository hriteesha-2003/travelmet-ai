"""T-135 check (§16.10): another user's resource is 404 on every user-owned endpoint.

Through the real app: routers, services and repositories on MongoDB. Only the queue
and the rate limiter are fakes (Redis). Alice owns a trip, its version and a job.
Bob, signed in, asks for each through every OWNED operation in the security
inventory, and every answer matches the one for an id that doesn't exist: same
status, same error, nothing that tells him Alice's exists. His writes change nothing,
and his lists don't show her trip. tests/unit/test_route_inventory.py keeps the
inventory complete.
"""

import re
import uuid
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database
from app.core.rate_limit import MemoryRateLimiter, get_rate_limiter
from app.main import create_app
from app.modules.assistant import repository as conversations_repository
from app.modules.auth.tokens import create_access_token
from app.modules.demo.recordings import Recording, documents
from app.modules.feedback import repository as feedback_repository
from app.modules.itinerary import repository as versions_repository
from app.modules.jobs import repository as jobs_repository
from app.modules.jobs.queue import get_assistant_queue, get_job_queue
from app.modules.sharing import repository as shares_repository
from app.modules.trips import repository as trips_repository
from tests.integration.test_jobs_mongodb import job_doc
from tests.security import inventory
from tests.security.inventory import Operation
from tests.unit.job_fakes import FakeQueue
from tests.unit.test_demo_seed import recording

pytestmark = pytest.mark.integration

ALICE, BOB = str(ObjectId()), str(ObjectId())
GROUPS = ("upcoming", "in_review", "past")
COLLECTIONS = (
    trips_repository.COLLECTION,
    versions_repository.COLLECTION,
    jobs_repository.COLLECTION,
    conversations_repository.COLLECTION,
    feedback_repository.COLLECTION,
    shares_repository.COLLECTION,  # T-408
)
(LIST,) = inventory.OWNER_LISTS
WRITES = sorted(op for op in inventory.OWNED if op[0] != "GET")
READS = sorted(op for op in inventory.OWNED if op[0] == "GET" and "events" not in op[1])


def run(client: TestClient, fn: Callable[[], Awaitable[Any]]) -> Any:
    assert client.portal is not None, "use TestClient inside `with`"
    return client.portal.call(fn)


class World:
    """Alice's trip, version and job in a fresh database, and a way to call the API."""

    def __init__(self, client: TestClient, db: Database, settings: Settings, queue: FakeQueue):
        self.client, self.db, self.queue = client, db, queue
        now = datetime.now(UTC)
        self.headers = {
            who: {
                "Authorization": "Bearer "
                + create_access_token(user_id=who, role="user", settings=settings, now=now)
            }
            for who in (ALICE, BOB)
        }
        trip, version = documents(Recording.model_validate(recording()), user_id=ALICE)
        job = job_doc(str(trip["_id"]), user_id=ALICE, status="succeeded")
        job["_id"] = ObjectId()

        # T-304: a reply of Alice's assistant that proposes a change to her plan.
        proposal_id, reply_id = str(ObjectId()), str(ObjectId())
        chat = {
            "user_id": ALICE,
            "trip_id": str(trip["_id"]),
            "updated_at": now,
            "messages": [{
                "id": reply_id, "role": "assistant", "text": "Here's a change.",
                "created_at": now,
                "proposal": {
                    "id": proposal_id, "version_id": str(version["_id"]), "revision": 0,
                    "changes": [{"activity_id": version["days"][0]["slots"][0]["id"],
                                 "action": "pin", "summary": "Pin it"}],
                    "status": "proposed",
                },
            }],
        }  # fmt: skip

        async def insert() -> None:
            await db[trips_repository.COLLECTION].insert_one(trip)
            await db[versions_repository.COLLECTION].insert_one(version)
            await db[jobs_repository.COLLECTION].insert_one(job)
            await db[conversations_repository.COLLECTION].insert_one(chat)

        run(client, insert)
        self.ids = {
            "trip_id": str(trip["_id"]),
            "version_id": str(version["_id"]),
            "job_id": str(job["_id"]),
            "activity_id": version["days"][0]["slots"][0]["id"],
            "proposal_id": proposal_id,
            "message_id": reply_id,
        }

    def call(self, op: Operation, who: str, ids: dict[str, str]) -> Any:
        method, template = op

        def fill(text: str) -> str:
            return re.sub(r"\{(\w+)\}", lambda m: ids[m.group(1)], text)

        body = inventory.BODIES.get(op)
        params = {k: fill(v) for k, v in inventory.QUERIES.get(op, {}).items()}
        return self.client.request(
            method, fill(template), headers=self.headers[who], json=body, params=params
        )

    def trips_listed(self, who: str, group: str) -> list[str]:
        page = self.client.get(LIST[1], params={"group": group}, headers=self.headers[who])
        assert page.status_code == 200, page.text
        return [item["id"] for item in page.json()["items"]]

    def snapshot(self) -> list[list[dict[str, Any]]]:
        async def read() -> list[list[dict[str, Any]]]:
            return [await self.db[c].find({}).to_list() for c in COLLECTIONS]

        result: list[list[dict[str, Any]]] = run(self.client, read)
        return result


@pytest.fixture
def world() -> Iterator[World]:
    settings = Settings(
        app_env="test",
        mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}",
        jwt_secret=SecretStr("j" * 64),
    )
    queue = FakeQueue()
    app = create_app(settings)
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_assistant_queue] = lambda: queue
    app.dependency_overrides[get_rate_limiter] = lambda: MemoryRateLimiter()
    with TestClient(app) as client:
        db: Database = app.state.db
        try:
            yield World(client, db, settings, queue)
        finally:
            run(client, lambda: db.client.drop_database(settings.mongodb_db))


def the_error(response: Any) -> tuple[int, dict[str, Any]]:
    body = response.json()
    body["error"].pop("request_id", None)
    return response.status_code, body


@pytest.mark.parametrize("op", sorted(inventory.OWNED))
def test_another_users_resource_answers_as_a_missing_one(world: World, op: Operation) -> None:
    theirs = world.call(op, BOB, world.ids)
    missing = world.call(op, BOB, {k: str(ObjectId()) for k in world.ids})
    malformed = world.call(op, BOB, {k: "not-an-id" for k in world.ids})

    assert theirs.status_code == 404, theirs.text
    assert the_error(theirs) == the_error(missing) == the_error(malformed)


@pytest.mark.parametrize("op", READS)
def test_the_owner_reads_the_same_resources(world: World, op: Operation) -> None:
    """So each 404 above is about the owner, not a wrong id or a broken route."""
    response = world.call(op, ALICE, world.ids)
    assert response.status_code == 200, response.text


def test_another_users_writes_change_nothing(world: World) -> None:
    before = world.snapshot()
    for op in WRITES:
        assert world.call(op, BOB, world.ids).status_code == 404
    assert world.snapshot() == before
    assert world.queue.enqueued == [] and world.queue.reviews == []
    assert world.queue.answers == []


def test_another_users_lists_leave_her_trip_out(world: World) -> None:
    assert [world.trips_listed(BOB, g) for g in GROUPS] == [[], [], []]
    hers = [trip for g in GROUPS for trip in world.trips_listed(ALICE, g)]
    assert hers == [world.ids["trip_id"]]


def rating_targets(ids: dict[str, str]) -> list[dict[str, str]]:
    """T-306: what POST /feedback names in its body, not its path (PERS-01)."""
    return [
        {"type": "activity", "id": ids["activity_id"], "version_id": ids["version_id"]},
        {"type": "itinerary", "id": ids["version_id"]},
        {"type": "assistant_reply", "id": ids["message_id"], "trip_id": ids["trip_id"]},
    ]


def test_another_users_stop_plan_and_reply_cannot_be_rated(world: World) -> None:
    url = f"{inventory.API}/feedback"

    def rate(who: str, target: dict[str, str]) -> Any:
        body = {"target": target, "rating": "down"}
        return world.client.post(url, json=body, headers=world.headers[who])

    before = world.snapshot()
    missing = {k: str(ObjectId()) for k in world.ids} | {"activity_id": world.ids["activity_id"]}
    for theirs, absent in zip(rating_targets(world.ids), rating_targets(missing), strict=True):
        refused = rate(BOB, theirs)
        assert refused.status_code == 404, refused.text
        assert the_error(refused) == the_error(rate(BOB, absent))
    assert world.snapshot() == before

    for target in rating_targets(world.ids):  # Alice's own, so each 404 above was about Bob
        assert rate(ALICE, target).status_code == 200
    listed = world.client.get(url, headers=world.headers[BOB])
    assert listed.status_code == 200 and listed.json() == {"items": []}
    hers = world.client.get(url, headers=world.headers[ALICE]).json()["items"]
    assert len(hers) == 3
