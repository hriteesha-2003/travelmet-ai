"""Create the read-only demo account and load its recorded trips (DISC-04, T-131).

Run from apps/api, after seed_destinations.py (MongoDB must be reachable at MONGODB_URL):

    .venv/bin/python scripts/seed_demo.py            # validate, then load
    .venv/bin/python scripts/seed_demo.py --check    # validate only (CI)

The trips come from data/demo/*.json, written by scripts/record_demo.py from real
runs of the planner. Every file is validated first; if any is invalid nothing is
written. The demo account's trips are replaced, so running it twice is safe.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from app.core.config import get_settings
from app.core.db import make_client
from app.modules.demo import service
from app.modules.demo.recordings import WANTED, Recording, RecordingError, load
from app.modules.demo.repository import DemoRepository, NotTheDemoError


async def seed(recordings: list[Recording]) -> int:
    settings = get_settings()
    client = make_client(settings)
    try:
        repo = DemoRepository(client[settings.mongodb_db])
        try:
            seeded = await service.seed(repo, recordings, now=datetime.now(UTC))
        except NotTheDemoError as exc:
            print(f"REFUSED: an ordinary account uses {exc}; the seed won't change it")
            return 1
        print(f"  demo account {seeded.user_id}: {seeded.trips} trips")
        return 0
    finally:
        await client.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate the files and write nothing")
    args = parser.parse_args(argv)
    try:
        recordings = load()
    except RecordingError as exc:
        print(f"INVALID:\n{exc}")
        return 1
    names = ", ".join(r.trip.destination.name for r in recordings) or "none"
    print(f"{len(recordings)} of {WANTED} demo trips recorded: {names}")
    if len(recordings) < WANTED:
        # Not an error: the account still works, with fewer trips. DISC-04 wants 3.
        print("  record the rest with scripts/record_demo.py against a running stack")
    if args.check:
        return 0
    return asyncio.run(seed(recordings))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
