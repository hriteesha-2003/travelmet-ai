"""The only code that reads the `destinations` collection (§11.1).

Curated datasets are shared reference data, not user-owned, so there is no
`user_id`. `scripts/seed_destinations.py` loads them (T-116); a destination
is Curated only once its audit passed. This module needs only each dataset's
identity (§8.4): slug, centre coordinates, search radius, country and its tier.
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from pymongo import ASCENDING, IndexModel

from app.core.db import Database, DbDep

COLLECTION = "destinations"

INDEXES = [IndexModel([("slug", ASCENDING)], unique=True, name="slug_unique")]  # §11.1

DEFAULT_RADIUS_KM = 10.0  # §8.4 identity default


@dataclass(frozen=True)
class CuratedArea:
    slug: str
    country_code: str | None
    lat: float
    lon: float
    radius_km: float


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

    async def curated_names(self) -> list[tuple[str, str, str | None]]:
        """(slug, display name, country) of each curated destination, by name."""
        names: list[tuple[str, str, str | None]] = []
        cursor = self._col.find({"tier": "curated"}, {"slug": 1, "name": 1, "country": 1})
        async for doc in cursor:
            if isinstance(doc.get("name"), str):
                names.append((doc["slug"], doc["name"], doc.get("country")))
        return sorted(names, key=lambda n: n[1].casefold())


def get_destination_repo(db: DbDep) -> DestinationRepository:
    return DestinationRepository(db)


DestinationRepoDep = Annotated[DestinationRepository, Depends(get_destination_repo)]
