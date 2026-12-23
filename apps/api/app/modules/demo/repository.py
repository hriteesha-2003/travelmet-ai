"""The only code that writes the demo account and its trips (T-131).

Used by `scripts/seed_demo.py` alone. Every trip and version query is scoped to the
demo user's id, like any user-owned query (§16.2).
"""

from datetime import datetime
from typing import Any

from app.core.db import Database
from app.modules.auth.permissions import DEMO_EMAIL, DEMO_NAME
from app.modules.auth.repository import COLLECTION as USERS
from app.modules.itinerary.repository import COLLECTION as VERSIONS
from app.modules.jobs.repository import COLLECTION as JOBS
from app.modules.trips.repository import COLLECTION as TRIPS


class NotTheDemoError(Exception):
    """An ordinary account holds the demo address; the seed won't touch it."""


class DemoRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def ensure_user(self, *, password_hash: str, now: datetime) -> str:
        """The demo account's id, creating it if it doesn't exist.

        An upsert on the unique email, so two seeds at once still make one account.
        """
        users = self._db[USERS]
        new_user = {
            "name": DEMO_NAME,
            "password_hash": password_hash,
            "role": "demo",
            "created_at": now.replace(microsecond=0),  # as registration stores it
        }
        await users.update_one({"email": DEMO_EMAIL}, {"$setOnInsert": new_user}, upsert=True)
        found = await users.find_one({"email": DEMO_EMAIL})
        if found is None or found.get("role") != "demo":
            raise NotTheDemoError(DEMO_EMAIL)
        return str(found["_id"])

    async def replace_trips(
        self, *, user_id: str, trips: list[dict[str, Any]], versions: list[dict[str, Any]]
    ) -> None:
        """The demo's trips become exactly these: running the seed twice is safe."""
        for collection in (VERSIONS, JOBS, TRIPS):
            await self._db[collection].delete_many({"user_id": user_id})
        if trips:
            await self._db[TRIPS].insert_many(trips)
        if versions:
            await self._db[VERSIONS].insert_many(versions)

    async def count_trips(self, *, user_id: str) -> int:
        return await self._db[TRIPS].count_documents({"user_id": user_id})
