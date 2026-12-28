"""Record the demo's trips from real runs of the planner (DISC-04, T-131).

Needs the whole stack running: API, worker, MongoDB, Redis and an LLM provider
(`docker compose up`, with Ollama or a hosted model), and the destinations seeded.
It plans each trip in DEMO_TRIPS through the public API, exactly as a user would:

    1. sign up a throwaway recorder account;
    2. find the destination, create the trip, generate it and wait for the plan;
    3. approve it (acknowledging the issues of a `needs_review` plan, which it reports);
    4. save the trip and its approved version to data/demo/<slug>.json.

Then run scripts/seed_demo.py to load them into the demo account. Re-record to
refresh prices, weather and dates; review each file before committing it.

    .venv/bin/python scripts/record_demo.py                      # all three
    .venv/bin/python scripts/record_demo.py --only jaipur        # one
    .venv/bin/python scripts/record_demo.py --api http://localhost:8000

The API and its providers see a generic User-Agent from the API's own settings;
this script sends nothing about the person running it.
"""

import argparse
import json
import secrets
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

OUT = Path(__file__).resolve().parents[3] / "data" / "demo"  # repo root, beside data/destinations
POLL_S = 3
TIMEOUT_S = 20 * 60  # a local 7-8B model can take minutes per plan

# What a recruiter can explore in a minute (UC-05): three destinations, three kinds of trip.
DEMO_TRIPS: list[dict[str, Any]] = [
    {
        "slug": "kolkata",
        "query": "Kolkata",
        "days": 3,
        "travellers": 2,
        "budget": {"amount_minor": 4_000_000, "currency": "INR"},  # INR 40,000
        "style": "cultural",
        "interests": ["history", "food"],
        "pace": "balanced",
        "stay_tier": "mid_range",
        "transport": "mixed",
    },
    {
        "slug": "jaipur",
        "query": "Jaipur",
        "days": 3,
        "travellers": 2,
        "budget": {"amount_minor": 5_000_000, "currency": "INR"},  # INR 50,000
        "style": "cultural",
        "interests": ["history", "art", "shopping"],
        "pace": "relaxed",
        "stay_tier": "premium",
        "transport": "taxi",
    },
    {
        # A budget in another currency, so the demo shows the FX conversion (BUD-07).
        "slug": "singapore",
        "query": "Singapore",
        "days": 2,
        "travellers": 1,
        "budget": {"amount_minor": 60_000, "currency": "USD"},  # USD 600
        "style": "foodie",
        "interests": ["food", "nature"],
        "pace": "packed",
        "stay_tier": "budget",
        "transport": "public_transit",
    },
]


class Recorder:
    def __init__(self, api: str) -> None:
        self.http = httpx.Client(base_url=f"{api.rstrip('/')}/api/v1", timeout=60)
        self.token = ""

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        response = self.http.request(method, path, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise SystemExit(f"{method} {path}: {response.status_code} {response.text[:300]}")
        return response.json() if response.content else None

    def sign_up(self) -> None:
        email = f"recorder-{secrets.token_hex(6)}@example.com"
        password = secrets.token_urlsafe(24)
        account = {"email": email, "password": password}
        self.call("POST", "/auth/register", json={"name": "Demo recorder", **account})
        self.token = self.call("POST", "/auth/login", json=account)["access_token"]

    def wait(self, job_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + TIMEOUT_S
        while time.monotonic() < deadline:
            job = self.call("GET", f"/jobs/{job_id}")
            if job["status"] in ("succeeded", "failed", "cancelled"):
                return dict(job)
            time.sleep(POLL_S)
        raise SystemExit(f"job {job_id} did not finish within {TIMEOUT_S // 60} minutes")

    def record(self, spec: dict[str, Any], start: date) -> Path:
        slug = spec["slug"]
        query = {"q": spec["query"], "limit": 5}
        found = self.call("GET", "/destinations/search", params=query)["items"]
        place = next((p for p in found if p["coverage"].get("curated_slug") == slug), None)
        if place is None:
            raise SystemExit(f"{slug}: no Curated match for {spec['query']!r}; seed destinations")
        body = {k: v for k, v in spec.items() if k not in ("slug", "query")}
        destination = {k: v for k, v in place.items() if k != "coverage"}
        body |= {"destination": destination, "start_date": start.isoformat()}
        trip = self.call("POST", "/trips", json=body)
        print(f"{slug}: trip {trip['id']} created; planning…", flush=True)

        planned = self.wait(self.call("POST", f"/trips/{trip['id']}/generate")["job_id"])
        if planned["status"] != "succeeded":
            raise SystemExit(f"{slug}: planning {planned['status']}: {planned.get('error')}")
        version_id = self.call("GET", f"/trips/{trip['id']}")["current_version_id"]
        version = self.call("GET", f"/versions/{version_id}")
        needs_review = version["status"] == "needs_review"
        if needs_review:
            print(f"{slug}: needs review: {[i['message'] for i in version['issues']]}")
        review = {"decision": "approve", "acknowledge_issues": needs_review}
        accepted = self.call("POST", f"/versions/{version_id}/review", json=review)
        decided = self.wait(accepted["job_id"])
        if decided["status"] != "succeeded":
            raise SystemExit(f"{slug}: approval {decided['status']}: {decided.get('error')}")

        recording = {
            "recorded_at": datetime.now(UTC).isoformat(),
            "trip": self.call("GET", f"/trips/{trip['id']}"),
            "version": self.call("GET", f"/versions/{version_id}"),
        }
        OUT.mkdir(parents=True, exist_ok=True)
        path = OUT / f"{slug}.json"
        text = json.dumps(recording, indent=2, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8")
        generation = recording["version"].get("generation") or {}
        print(f"{slug}: saved {path.name} ({generation.get('provider')} {generation.get('model')})")
        return path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000", help="the running API's base URL")
    parser.add_argument("--only", choices=[t["slug"] for t in DEMO_TRIPS], help="record one trip")
    args = parser.parse_args(argv)

    recorder = Recorder(args.api)
    start = date.today() + timedelta(days=30)  # within the forecast horizon soon after
    try:
        recorder.sign_up()
        for spec in DEMO_TRIPS:
            if args.only in (None, spec["slug"]):
                recorder.record(spec, start)
    except httpx.HTTPError as exc:
        raise SystemExit(f"Can't reach the API at {args.api}: {exc}. Is it running?") from None
    print("Done. Check the files, then run scripts/seed_demo.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
