"""scripts/smoke_deploy.py (T-409, §20.4 step 4) against a fake deployment."""

import copy
import json
import sys
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import smoke_deploy  # noqa: E402

FIXTURE = Path(__file__).parents[4] / "packages/contracts/fixtures/itinerary/jaipur_proposed.json"
VERSION: dict[str, Any] = json.loads(FIXTURE.read_text())
TRIP = {"id": "t1", "destination": {"name": "Jaipur"}, "current_version_id": "v1"}


def deployment(
    *,
    trips: list[dict[str, Any]] | None = None,
    version: dict[str, Any] | None = None,
    database: str = "ok",
    demo_status: int = 200,
) -> tuple[httpx.Client, list[str]]:
    """A web host plus API, answering like the real one; records every request."""
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        path = request.url.path
        if path in ("/", "/trips/smoke-test"):
            return httpx.Response(200, html="<!doctype html><div id=root></div>")
        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "database": database})
        if path == "/api/v1/auth/demo" and request.method == "POST":
            if demo_status != 200:
                return httpx.Response(demo_status, json={"error": {"code": "demo_unavailable"}})
            return httpx.Response(200, json={"access_token": "a1", "user": {"role": "demo"}})
        assert request.headers.get("Authorization") == "Bearer a1", path
        if path == "/api/v1/trips":
            return httpx.Response(200, json={"items": [TRIP] if trips is None else trips})
        if path == "/api/v1/versions/v1":
            return httpx.Response(200, json=VERSION if version is None else version)
        return httpx.Response(404)

    client = httpx.Client(base_url="https://travelmet.test", transport=httpx.MockTransport(answer))
    return client, seen


def failed(checks: list[smoke_deploy.Check]) -> list[str]:
    return [f"{c.name}: {c.detail}" for c in checks if not c.ok]


def test_a_healthy_deployment_passes_and_only_reads() -> None:
    client, seen = deployment()

    checks = smoke_deploy.smoke(client)

    assert failed(checks) == []
    assert [c.name for c in checks] == [
        "web app served at /",
        "web app served at /trips/smoke-test",
        "API healthy, database up",
        "demo sign-in",
        "demo trips listed",
        "Jaipur: plan loads",
        "Jaipur: every value sourced, OSM attributed, stops placed",
    ]
    assert [s for s in seen if not s.startswith("GET")] == [
        "POST /api/v1/auth/demo"
    ]  # never a plan


def test_an_unseeded_demo_says_what_to_do() -> None:
    client, _ = deployment(trips=[])
    assert failed(smoke_deploy.smoke(client)) == [
        "demo trips listed: 0 trips, 0 with a plan: seed the demo (scripts/seed_demo.py)"
    ]

    client, _ = deployment(demo_status=503)
    [problem] = failed(smoke_deploy.smoke(client))
    assert problem.startswith("demo sign-in: 503")


def test_the_database_being_down_fails() -> None:
    client, _ = deployment(database="unreachable")
    assert [p.split(":")[0] for p in failed(smoke_deploy.smoke(client))] == [
        "API healthy, database up"
    ]


def test_unsourced_values_missing_attribution_and_unplaced_stops_fail() -> None:
    broken = copy.deepcopy(VERSION)
    first = broken["days"][0]["slots"][0]
    first["place"]["name"].pop("source")
    broken["days"][0]["slots"][1]["place"]["name"]["source"]["attribution"] = ""
    first["place"]["lat"] = None

    client, _ = deployment(version=broken)
    [problem] = failed(smoke_deploy.smoke(client))

    assert "$.days[0].slots[0].place.name has no source" in problem
    assert "$.days[0].slots[1].place.name is OpenStreetMap data without attribution" in problem
    assert "day 1: osm:way/1001 has no coordinates" in problem


def test_the_golden_plans_meet_the_rules() -> None:
    for name in ("jaipur_proposed", "jaipur_needs_review"):
        plan = json.loads((FIXTURE.parent / f"{name}.json").read_text())
        assert smoke_deploy.plan_problems(plan) == []
