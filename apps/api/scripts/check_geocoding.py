"""Try the Photon adapter against the real service (T-107, A-01).

Run from apps/api:  .venv\\Scripts\\python scripts\\check_geocoding.py Kolkata Jaipur
No cache, so every query reaches Photon: keep it to a few (its fair-use terms).
"""

import asyncio
import sys
import time

from app.core.config import get_settings
from app.integrations.base import Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.geocoding import PhotonGeocoder
from app.integrations.timezones import OfflineTimeZones


async def main(queries: list[str]) -> int:
    settings = get_settings()
    failed = 0
    async with make_http_client(settings) as client:
        geocoder = PhotonGeocoder(
            client=client, cache=NoCache(), time_zones=OfflineTimeZones(), settings=settings
        )
        for query in queries:
            started = time.perf_counter()
            result = await geocoder.search(query, limit=3)
            took = time.perf_counter() - started
            print(f"\n{query!r} ({took:.2f} s)")
            if isinstance(result, Unavailable):
                failed += 1
                print(f"  unavailable: {result.reason} - {result.message}")
                continue
            if not result:
                print("  no matches")
            for p in result:
                where = ", ".join(x for x in (p.region, p.country) if x)
                print(
                    f"  {p.name} ({where}) [{p.kind}] {p.lat:.4f},{p.lon:.4f} "
                    f"tz={p.time_zone.value} osm={p.osm_id}"
                )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:] or ["Kolkata", "Jaipur", "Singapore"])))
