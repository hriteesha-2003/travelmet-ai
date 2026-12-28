"""Curated-destination lookup against a real MongoDB (T-108, §8.7).

The documents are test fixtures shaped like T-116's datasets, not real curated data.
"""

import asyncio
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.db import ensure_indexes, make_client
from app.modules.destinations import repository
from app.modules.destinations.dataset import DATA_DIR, load_dataset, load_defaults
from app.modules.destinations.repository import DestinationRepository

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from seed_destinations import defaults_document, document  # noqa: E402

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


async def exercise_datasets() -> None:
    """The planning graph reads whole datasets and the shared defaults (T-121), as the
    seed script stores them: the real files, round-tripped exactly."""
    settings = Settings(app_env="test", mongodb_db=f"travelmet_test_{uuid.uuid4().hex[:8]}")
    client = make_client(settings)
    db = client[settings.mongodb_db]
    now = datetime(2026, 12, 22, tzinfo=UTC)
    try:
        repo = DestinationRepository(db)
        assert await repo.dataset("jaipur") is None
        assert await repo.defaults() is None

        jaipur, defaults = load_dataset(DATA_DIR / "jaipur.yaml"), load_defaults()
        await db[repository.COLLECTION].insert_many(
            [
                document(jaipur, now),
                defaults_document(defaults, now),
                {
                    "slug": "broken",
                    "name": "Broken",
                    "tier": "curated",
                    "centre": {"lat": 1, "lon": 2},
                },
            ]
        )
        assert await repo.dataset("jaipur") == jaipur  # amounts exact: stored as strings
        assert await repo.defaults() == defaults
        assert await repo.dataset(repository.DEFAULTS_SLUG) is None  # not a destination
        assert await repo.dataset("broken") is None  # unreadable: planned without it
        # The defaults document is never mistaken for a destination.
        assert {a.slug for a in await repo.curated_areas()} == {"jaipur", "broken"}
        assert [n[0] for n in await repo.curated_names()] == ["broken", "jaipur"]
    finally:
        await client.drop_database(settings.mongodb_db)
        await client.close()


def test_datasets_and_defaults() -> None:
    asyncio.run(exercise_datasets())
