"""Curated-destination lookup against a real MongoDB (T-108, §8.7).

The documents are test fixtures shaped like T-116's datasets, not real curated data.
"""

import asyncio
import uuid

import pytest

from app.core.config import Settings
from app.core.db import ensure_indexes, make_client
from app.modules.destinations import repository
from app.modules.destinations.repository import DestinationRepository

pytestmark = pytest.mark.integration


async def exercise_repository() -> None:
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    db = client[settings.mongodb_db]
    try:
        await ensure_indexes(db, {repository.COLLECTION: repository.INDEXES})
        repo = DestinationRepository(db)
        assert await repo.curated_areas() == []

        await db[repository.COLLECTION].insert_many(
            [
                {
                    "slug": "test-curated",
                    "tier": "curated",
                    "country_code": "in",
                    "centre": {"lat": 26.9, "lon": 75.8},
                    "radius_km": 12,
                },
                {"slug": "test-default-radius", "tier": "curated", "centre": {"lat": 1, "lon": 2}},
                {"slug": "test-audit-failed", "tier": "map_only", "centre": {"lat": 3, "lon": 4}},
                {"slug": "test-no-centre", "tier": "curated"},
            ]
        )

        areas = {a.slug: a for a in await repo.curated_areas()}
        assert set(areas) == {"test-curated", "test-default-radius"}
        assert areas["test-curated"].country_code == "IN"
        assert areas["test-curated"].radius_km == 12
        assert areas["test-default-radius"].radius_km == repository.DEFAULT_RADIUS_KM

        indexes = await db[repository.COLLECTION].index_information()
        assert indexes["slug_unique"]["unique"] is True
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_curated_areas() -> None:
    asyncio.run(exercise_repository())
