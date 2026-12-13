"""T-008: write the API's OpenAPI spec to packages/contracts/openapi.json.

The web app generates its TypeScript types from this file (`npm run gen:api`).
No server or database is needed: FastAPI builds the spec from the routes and
Pydantic models; the startup hook (which connects to MongoDB) never runs.

    python scripts/export_openapi.py            # write the file
    python scripts/export_openapi.py --check    # exit 1 if the file is out of date (CI)
"""

import argparse
import json
import sys
from pathlib import Path

from app.main import create_app

OUTPUT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "openapi.json"


def render() -> str:
    spec = create_app().openapi()
    # Stable output (sorted keys, fixed indent, final newline) so diffs stay small.
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args()

    content = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != content:
            print(
                f"{OUTPUT} is out of date. Run: python scripts/export_openapi.py",
                file=sys.stderr,
            )
            return 1
        print(f"{OUTPUT.name} is up to date")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
