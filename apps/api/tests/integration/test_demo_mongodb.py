"""The demo seed against a real MongoDB (DISC-04, T-131, §16.2).

The seed deletes and re-inserts the demo account's trips, so the checks here are the
ones that matter for everyone else: it touches no other user's trips, versions or
jobs, two seeds make one account, and an ordinary account at the demo address is
left alone. Then the app's own repositories read the seeded trip back.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from pydantic import SecretStr

from app.core.config import Settings
from app.core.db import Database, ensure_indexes, make_client
from app.modules.auth import repository as users_repository
from app.modules.auth.permissions import DEMO_EMAIL
from app.modules.demo import service
from app.modules.demo.recordings import Recording
from app.modules.demo.repository import DemoRepository, NotTheDemoError
from app.modules.itinerary import repository as versions_repository
from app.modules.itinerary.repository import VersionRepository
from app.modules.jobs import repository as jobs_repository
from app.modules.trips import repository as trips_repository
from app.modules.trips.repository import TripRepository
from tests.unit.test_demo_seed import recording

pytestmark = pytest.mark.integration

NOW = datetime(2027, 1, 20, 9, 0, tzinfo=UTC)
OTHER = "u_other"


async def with_db(check: Any) -> None:
    settings = Settings(
        app_env="test",
        mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}",
        jwt_secret=SecretStr("j" * 64),
    )
    client = make_client(settings)
    db: Database = client[settings.mongodb_db]
    try:
        await ensure_indexes(
            db,
            {
                users_repository.COLLECTION: users_repository.INDEXES,
                trips_repository.COLLECTION: trips_repository.INDEXES,
                versions_repository.COLLECTION: versions_repository.INDEXES,
            },
        )
        await check(db)
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_seeding_twice_makes_one_account_with_the_recorded_trips() -> None:
    async def check(db: Database) -> None:
        repo = DemoRepository(db)
        recs = [Recording.model_validate(recording()) for _ in range(3)]
        first = await service.seed(repo, recs, now=NOW)
        again = await service.seed(repo, recs, now=NOW)

        assert first.user_id == again.user_id and again.trips == 3
        assert await db[users_repository.COLLECTION].count_documents({}) == 1
        user = await db[users_repository.COLLECTION].find_one({"email": DEMO_EMAIL})
        assert user is not None and user["role"] == "demo"

        stored = db[trips_repository.COLLECTION].find({"user_id": again.user_id})
        trip_ids = [str(doc["_id"]) async for doc in stored]
        assert len(trip_ids) == 3
        trip = await TripRepository(db).get(user_id=again.user_id, trip_id=trip_ids[0])
        assert trip is not None and trip["status"] == "approved"
        version = await VersionRepository(db).get(
            user_id=again.user_id, version_id=trip["approved_version_id"]
        )
        assert version is not None and version["status"] == "approved"
        assert version["trip_id"] == trip_ids[0]

    asyncio.run(with_db(check))


def test_seeding_into_the_database_it_was_recorded_in() -> None:
    """record_demo.py's own copy is still there; the seed's copy names its job apart."""

    async def check(db: Database) -> None:
        rec = Recording.model_validate(recording())
        mine = rec.version.model_dump(mode="json", by_alias=True, exclude={"id"})
        await db[versions_repository.COLLECTION].insert_one({**mine, "_id": ObjectId()})
        seeded = await service.seed(DemoRepository(db), [rec], now=NOW)
        assert seeded.trips == 1
        assert await db[versions_repository.COLLECTION].count_documents({}) == 2

    asyncio.run(with_db(check))


def test_the_seed_leaves_other_users_alone() -> None:
    async def check(db: Database) -> None:
        for collection in (
            trips_repository.COLLECTION,
            versions_repository.COLLECTION,
            jobs_repository.COLLECTION,
        ):
            await db[collection].insert_one({"_id": ObjectId(), "user_id": OTHER})
        await service.seed(DemoRepository(db), [Recording.model_validate(recording())], now=NOW)
        await service.seed(DemoRepository(db), [], now=NOW)

        for collection in (
            trips_repository.COLLECTION,
            versions_repository.COLLECTION,
            jobs_repository.COLLECTION,
        ):
            assert await db[collection].count_documents({"user_id": OTHER}) == 1, collection

    asyncio.run(with_db(check))


def test_an_ordinary_account_at_the_demo_address_is_not_changed() -> None:
    async def check(db: Database) -> None:
        users = db[users_repository.COLLECTION]
        await users.insert_one(
            {"email": DEMO_EMAIL, "name": "Someone", "password_hash": "x", "role": "user"}
        )
        with pytest.raises(NotTheDemoError):
            await service.seed(DemoRepository(db), [], now=NOW)
        user = await users.find_one({"email": DEMO_EMAIL})
        assert user is not None and user["role"] == "user" and user["password_hash"] == "x"

    asyncio.run(with_db(check))
