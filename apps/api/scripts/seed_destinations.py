"""Load the curated datasets into the `destinations` collection (§8.4, T-116).

Run from apps/api (MongoDB must be reachable at MONGODB_URL):
    .venv\\Scripts\\python scripts\\seed_destinations.py            # validate and load
    .venv\\Scripts\\python scripts\\seed_destinations.py --check    # validate only (CI)

Every file is validated first; if any is invalid nothing is written. Each
dataset replaces its own document (matched by slug), so running it twice is
safe. A destination counts as Curated only once its audit has passed. The shared
defaults (_defaults.yaml: visit durations) are stored too, under the slug
`_defaults`: the planning worker reads them from MongoDB, not from these files.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.config import get_settings
from app.core.db import make_client
from app.modules.destinations.dataset import (
    Dataset,
    DatasetError,
    Defaults,
    load_all,
    load_defaults,
)
from app.modules.destinations.repository import COLLECTION, DEFAULTS_SLUG


def document(ds: Dataset, seeded_at: datetime) -> dict[str, Any]:
    doc = ds.model_dump(mode="json")  # Decimals become strings: exact, no float rounding
    doc["tier"] = ds.tier
    doc["seeded_at"] = seeded_at
    return doc


def defaults_document(defaults: Defaults, seeded_at: datetime) -> dict[str, Any]:
    return {
        "slug": DEFAULTS_SLUG,
        "kind": "defaults",
        **defaults.model_dump(mode="json"),
        "seeded_at": seeded_at,
    }


async def seed(defaults: Defaults, datasets: list[Dataset]) -> None:
    settings = get_settings()
    client = make_client(settings)
    try:
        col = client[settings.mongodb_db][COLLECTION]
        now = datetime.now(UTC)
        doc = defaults_document(defaults, now)
        await col.replace_one({"slug": DEFAULTS_SLUG}, doc, upsert=True)
        print(f"  defaults: loaded ({len(defaults.durations.minutes)} visit durations)")
        for ds in datasets:
            await col.replace_one({"slug": ds.slug}, document(ds, now), upsert=True)
            print(f"  {ds.slug}: loaded as {ds.tier} ({len(ds.fees)} fees, {len(ds.refs)} refs)")
    finally:
        await client.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate the files and write nothing")
    args = parser.parse_args(argv)
    try:
        defaults = load_defaults()
        datasets = load_all()
    except DatasetError as exc:
        print(f"INVALID: {exc}")
        return 1
    print(f"{len(datasets)} datasets valid: {', '.join(d.slug for d in datasets)}")
    if not args.check:
        asyncio.run(seed(defaults, datasets))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
