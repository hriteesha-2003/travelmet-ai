"""Coverage audit for curated destinations (DATA-10, §8.8, T-116).

Run from apps/api:
    .venv\\Scripts\\python scripts\\audit_coverage.py kolkata jaipur singapore
    .venv\\Scripts\\python scripts\\audit_coverage.py --all

Reads OpenStreetMap (Overpass), OSRM and Frankfurter live (no cache) and writes
docs/coverage/<slug>.md. Public Overpass instances are often busy: set
OVERPASS_URL to another instance if the default refuses (ADR 0006).
Exit code 1 if any audit failed or could not run.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from app.core.config import get_settings
from app.integrations.base import Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.fx import FrankfurterRates
from app.integrations.places import OverpassPlaces
from app.integrations.routing import OsrmRouting, Point
from app.modules.destinations.audit import audit, render
from app.modules.destinations.dataset import DATA_DIR, Dataset, load_all, load_dataset

REPORT_DIR = DATA_DIR.parents[1] / "docs" / "coverage"
COMPARE_WITH = {"INR": "USD"}  # the rate the audit asks for: local currency to this
MAX_ROUTE_STOPS = 5


async def run(ds: Dataset) -> bool:
    settings = get_settings()
    async with make_http_client(settings) as client:
        cache = NoCache()
        places = await OverpassPlaces(client=client, cache=cache, settings=settings).around(
            ds.centre.lat, ds.centre.lon, radius_m=int(ds.radius_km * 1000)
        )
        # Sample routes: the centre to the first curated attractions found on the map.
        stops: list[tuple[str, Point]] = [("Centre", Point(lat=ds.centre.lat, lon=ds.centre.lon))]
        if not isinstance(places, Unavailable):
            by_id = {i: p for p in places.places for i in (p.id, *p.also_ids)}
            for fee in ds.fees:
                place = next((by_id[i] for i in fee.osm_ids if i in by_id), None)
                if place and len(stops) < MAX_ROUTE_STOPS:
                    stops.append((fee.name, Point(lat=place.lat, lon=place.lon)))
        matrix = None
        if len(stops) > 1:
            matrix = await OsrmRouting(client=client, cache=cache, settings=settings).matrix(
                [p for _, p in stops]
            )
        quote = COMPARE_WITH.get(ds.currency, "INR")
        fx = await FrankfurterRates(client=client, cache=cache, settings=settings).rate(
            ds.currency, quote
        )
    result = audit(
        ds,
        places=places,
        matrix=matrix,
        route_labels=[label for label, _ in stops],
        fx=fx,
        run_at=datetime.now(UTC),
    )
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"{ds.slug}.md"
    path.write_text(render(result), encoding="utf-8", newline="\n")
    print(f"{ds.slug}: {'PASSED' if result.passed else 'FAILED'} -> {path}")
    for check in result.checks:
        print(f"  {'ok ' if check.passed else '!! '}{check.name}: {check.detail}")
    return result.passed


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("slugs", nargs="*")
    parser.add_argument(
        "--all", action="store_true", help="audit every dataset in data/destinations"
    )
    args = parser.parse_args(argv)
    datasets = (
        load_all() if args.all else [load_dataset(DATA_DIR / f"{s}.yaml") for s in args.slugs]
    )
    if not datasets:
        parser.error("name at least one destination, or pass --all")
    results = []
    for i, ds in enumerate(datasets):
        if i:
            await asyncio.sleep(10)  # be gentle with the public Overpass instance
        results.append(await run(ds))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
