"""Time zone from coordinates, offline (DATA-01, §8.3).

Uses timezonefinder's packaged boundary data (timezone-boundary-builder, derived
from OpenStreetMap, ODbL). Loading the data takes ~2 s, so it happens once per
process, in a worker thread, the first time a lookup is needed.
"""

import asyncio
import threading
from functools import lru_cache
from typing import Annotated, Protocol

from fastapi import Depends
from timezonefinder import TimezoneFinder

DATA_NAME = "timezone-boundary-builder via timezonefinder"
DATA_URL = "https://github.com/evansiroky/timezone-boundary-builder"
DATA_LICENCE = "ODbL-1.0"


class TimeZoneLookup(Protocol):
    async def at(self, *, lat: float, lon: float) -> str | None: ...


_load_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load() -> TimezoneFinder:
    return TimezoneFinder()


def _finder() -> TimezoneFinder:
    with _load_lock:  # two first lookups at once must not load the data twice
        return _load()


def _lookup(lat: float, lon: float) -> str | None:
    return _finder().timezone_at(lat=lat, lng=lon)


class OfflineTimeZones:
    """IANA zone name (e.g. "Asia/Kolkata") for a point, or None if unknown."""

    async def at(self, *, lat: float, lon: float) -> str | None:
        return await asyncio.to_thread(_lookup, lat, lon)


# --- FastAPI dependency (trip creation, T-109) --------------------------------------------


def get_time_zones() -> TimeZoneLookup:
    return OfflineTimeZones()


TimeZonesDep = Annotated[TimeZoneLookup, Depends(get_time_zones)]
