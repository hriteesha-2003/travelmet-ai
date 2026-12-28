"""The only code that reads the `destinations` collection (§11.1).

Curated datasets are shared reference data, not user-owned, so there is no
`user_id`. `scripts/seed_destinations.py` loads them (T-116); a destination
is Curated only once its audit passed. Coverage needs only each dataset's
identity (§8.4): slug, centre coordinates, search radius, country and its tier.
The planning graph reads whole datasets, and the shared defaults (visit durations),
which the seed stores as one more document with the reserved slug `_defaults`.
"""

import logging
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends
from pydantic import ValidationError
from pymongo import ASCENDING, IndexModel

from app.core.db import Database, DbDep
from app.modules.destinations.dataset import Dataset, Defaults

logger = logging.getLogger(__name__)

COLLECTION = "destinations"
DEFAULTS_SLUG = "_defaults"  # dataset slugs start with a letter, so this can't clash
SEED_FIELDS = ("_id", "tier", "seeded_at", "kind")  # added by the seed, not in the files

INDEXES = [IndexModel([("slug", ASCENDING)], unique=True, name="slug_unique")]  # §11.1

DEFAULT_RADIUS_KM = 10.0  # §8.4 identity default


@dataclass(frozen=True)
class CuratedArea:
    slug: str
    country_code: str | None
    lat: float
    lon: float
    radius_km: float


@dataclass(frozen=True)
class FeaturedArea:
    """A curated destination as the landing page shows it (ADR 0073)."""

    slug: str
    name: str
    country: str | None
    lat: float
    lon: float
    time_zone: str | None
    wikidata: str | None
    country_code: str | None = None


class DestinationRepository:
    def __init__(self, db: Database) -> None:
        self._col = db[COLLECTION]

    async def curated_areas(self) -> list[CuratedArea]:
        """Destinations whose dataset passed the audit (tier "curated")."""
        areas: list[CuratedArea] = []
        cursor = self._col.find(
            {"tier": "curated"},
            {"slug": 1, "country_code": 1, "centre": 1, "radius_km": 1},
        )
        async for doc in cursor:
            centre = doc.get("centre") or {}
            if "lat" not in centre or "lon" not in centre:
                continue  # incomplete dataset: never treat it as covering anything
            code = doc.get("country_code")
            areas.append(
                CuratedArea(
                    slug=doc["slug"],
                    country_code=code.upper() if isinstance(code, str) else None,
                    lat=float(centre["lat"]),
                    lon=float(centre["lon"]),
                    radius_km=float(doc.get("radius_km") or DEFAULT_RADIUS_KM),
                )
            )
        return areas

    async def featured(self) -> list[FeaturedArea]:
        """The curated destinations, by name, with what the landing page shows of each."""
        found: list[FeaturedArea] = []
        cursor = self._col.find(
            {"tier": "curated"},
            {
                "slug": 1,
                "name": 1,
                "country": 1,
                "country_code": 1,
                "centre": 1,
                "time_zone": 1,
                "wikidata": 1,
            },  # fmt: skip
        )
        async for doc in cursor:
            centre = doc.get("centre") or {}
            if not isinstance(doc.get("name"), str) or "lat" not in centre or "lon" not in centre:
                continue  # incomplete dataset: never shown
            found.append(
                FeaturedArea(
                    slug=doc["slug"],
                    name=doc["name"],
                    country=doc.get("country"),
                    lat=float(centre["lat"]),
                    lon=float(centre["lon"]),
                    time_zone=doc.get("time_zone"),
                    wikidata=doc.get("wikidata"),
                    country_code=code.upper()
                    if isinstance(code := doc.get("country_code"), str)
                    else None,
                )
            )
        return sorted(found, key=lambda area: area.name.casefold())

    async def curated_names(self) -> list[tuple[str, str, str | None]]:
        """(slug, display name, country) of each curated destination, by name."""
        names: list[tuple[str, str, str | None]] = []
        cursor = self._col.find({"tier": "curated"}, {"slug": 1, "name": 1, "country": 1})
        async for doc in cursor:
            if isinstance(doc.get("name"), str):
                names.append((doc["slug"], doc["name"], doc.get("country")))
        return sorted(names, key=lambda n: n[1].casefold())

    async def dataset(self, slug: str) -> Dataset | None:
        """A destination's whole curated dataset, as seeded. None if it isn't there or no
        longer reads as a valid dataset: the caller then plans without curated values."""
        doc = await self._col.find_one({"slug": slug, "kind": {"$ne": "defaults"}})
        return _validated(Dataset, doc, slug)

    async def defaults(self) -> Defaults | None:
        """The shared defaults (visit durations by kind of place), as seeded."""
        doc = await self._col.find_one({"slug": DEFAULTS_SLUG}, {"slug": 0})
        return _validated(Defaults, doc, DEFAULTS_SLUG)


def _validated[M: (Dataset, Defaults)](
    model: type[M], doc: dict[str, Any] | None, slug: str
) -> M | None:
    if doc is None:
        return None
    try:
        return model.model_validate({k: v for k, v in doc.items() if k not in SEED_FIELDS})
    except ValidationError as exc:
        logger.warning("dataset_unreadable", extra={"slug": slug, "errors": exc.error_count()})
        return None


def get_destination_repo(db: DbDep) -> DestinationRepository:
    return DestinationRepository(db)


DestinationRepoDep = Annotated[DestinationRepository, Depends(get_destination_repo)]
