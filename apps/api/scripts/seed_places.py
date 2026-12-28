"""Fill the places cache for every curated destination (ADR 0077).

Public Overpass servers refuse some hosts' shared addresses (Render's free plan), so a
deployed planner may never get its places. Run this from a machine Overpass answers;
it asks Overpass once per curated destination, for the same centre and radius the
planner uses, and stores the answer in the deployment's cache for --days. Plans for
those destinations then read the cache and never call Overpass. Run it again before the
entries expire.

From apps/api, with MONGODB_URL (and MONGODB_DB) pointing at the deployment's database:

    .venv/bin/python scripts/seed_places.py            # 60 days
    .venv/bin/python scripts/seed_places.py --days 30
"""

import argparse
import asyncio
import sys
from datetime import timedelta
from typing import Any

from app.core.config import get_settings
from app.core.db import make_client
from app.integrations.base import Unavailable, make_http_client
from app.integrations.cache import MongoCache
from app.integrations.places import OverpassPlaces
from app.modules.destinations.repository import DestinationRepository


class FreshCache:
    """Reads nothing, so Overpass is always asked; writes to the real cache."""

    def __init__(self, cache: MongoCache) -> None:
        self._cache = cache

    async def get(self, key: str) -> Any | None:
        return None

    async def set(self, key: str, *, provider: str, value: Any, ttl: timedelta) -> None:
        await self._cache.set(key, provider=provider, value=value, ttl=ttl)


async def seed(days: int) -> int:
    settings = get_settings().model_copy(update={"places_cache_ttl_days": days})
    client = make_client(settings)
    try:
        db = client[settings.mongodb_db]
        areas = await DestinationRepository(db).curated_areas()
        if not areas:
            print("No curated destinations: run scripts/seed_destinations.py first.")
            return 1
        failed = 0
        async with make_http_client(settings) as http:
            places = OverpassPlaces(
                client=http, cache=FreshCache(MongoCache(db)), settings=settings
            )
            for area in sorted(areas, key=lambda a: a.slug):
                found = await places.around(
                    area.lat, area.lon, radius_m=round(area.radius_km * 1000)
                )
                if isinstance(found, Unavailable):
                    failed += 1
                    print(f"  {area.slug}: FAILED ({found.message})")
                else:
                    print(f"  {area.slug}: {len(found.places)} places, cached for {days} days")
        return 1 if failed else 0
    finally:
        await client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--days", type=int, default=60, help="how long the entries are kept (default 60)"
    )
    return asyncio.run(seed(parser.parse_args().days))


if __name__ == "__main__":
    sys.exit(main())
