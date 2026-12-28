"""Smoke-test a deployed Travelmet (§20.4 step 4, T-409).

Run from apps/api against the public web URL (the one people open):

    .venv/bin/python scripts/smoke_deploy.py https://travelmet.example.com

It reads, and signs in to the demo once (which only adds a demo session). It never
starts a plan. Checks, in order:

1. The web app is served, and a deep link such as /trips/x loads it too.
2. /health answers, with the database up.
3. "Try the demo" works: POST /api/v1/auth/demo gives a demo session.
4. The demo has trips, and each trip's plan loads.
5. Every factual value in each plan has a source (§3: {value, source}), every
   OpenStreetMap value carries its attribution (ODbL), and every stop has coordinates
   for the map.

Map tiles, the look of each screen and the keyboard pass stay manual: see
docs/deploy.md. Exits 1 if any check fails.
"""

import argparse
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

TIMEOUT_S = 30.0  # free container hosts may sleep; the first request wakes them


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""


def values(node: Any, path: str = "$") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every {value, ...} object in a document, with where it is."""
    if isinstance(node, dict):
        if "value" in node:
            yield path, node
        for key, child in node.items():
            yield from values(child, f"{path}.{key}")
    elif isinstance(node, list):
        for i, child in enumerate(node):
            yield from values(child, f"{path}[{i}]")


def plan_problems(version: dict[str, Any]) -> list[str]:
    """What a plan breaks of §3's rules: unsourced values, OSM without attribution,
    stops the map can't place."""
    problems: list[str] = []
    for path, field in values(version):
        source = field.get("source")
        if not isinstance(source, dict):
            problems.append(f"{path} has no source")
        elif source.get("type") == "osm" and not source.get("attribution"):
            problems.append(f"{path} is OpenStreetMap data without attribution")
    for day in version.get("days", []):
        for stop in day.get("slots", []):
            place = stop.get("place", {})
            if not isinstance(place.get("lat"), int | float) or not isinstance(
                place.get("lon"), int | float
            ):
                problems.append(
                    f"day {day.get('day')}: {place.get('id') or stop.get('id')} has no coordinates"
                )
    return problems


def smoke(client: httpx.Client) -> list[Check]:
    checks: list[Check] = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        checks.append(Check(name, ok, detail))
        return ok

    for path in ("/", "/trips/smoke-test"):
        page = client.get(path)
        check(
            f"web app served at {path}",
            page.status_code == 200 and "text/html" in page.headers.get("content-type", ""),
            f"{page.status_code} {page.headers.get('content-type', '')}",
        )

    health = client.get("/health")
    body = (
        health.json()
        if health.headers.get("content-type", "").startswith("application/json")
        else {}
    )
    check(
        "API healthy, database up",
        health.status_code == 200 and body.get("database") == "ok",
        f"{health.status_code} {body}",
    )

    demo = client.post("/api/v1/auth/demo")
    if not check(
        "demo sign-in",
        demo.status_code == 200 and demo.json().get("user", {}).get("role") == "demo",
        f"{demo.status_code} {demo.text[:200]}",
    ):
        return checks
    auth = {"Authorization": f"Bearer {demo.json()['access_token']}"}

    listed = client.get("/api/v1/trips", headers=auth)
    trips = listed.json().get("items", []) if listed.status_code == 200 else []
    planned = [t for t in trips if t.get("current_version_id")]
    if not check(
        "demo trips listed",
        bool(planned),
        f"{len(trips)} trips, {len(planned)} with a plan"
        + ("" if planned else ": seed the demo (scripts/seed_demo.py)"),
    ):
        return checks

    for trip in planned:
        name = trip["destination"]["name"]
        version = client.get(f"/api/v1/versions/{trip['current_version_id']}", headers=auth)
        if not check(f"{name}: plan loads", version.status_code == 200, str(version.status_code)):
            continue
        problems = plan_problems(version.json())
        check(
            f"{name}: every value sourced, OSM attributed, stops placed",
            not problems,
            "; ".join(problems[:5])
            + (f" (+{len(problems) - 5} more)" if len(problems) > 5 else ""),
        )
    return checks


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="the public web URL, e.g. https://travelmet.example.com")
    args = parser.parse_args(argv)
    with httpx.Client(
        base_url=args.url.rstrip("/"), timeout=TIMEOUT_S, follow_redirects=True
    ) as client:
        try:
            checks = smoke(client)
        except httpx.HTTPError as error:
            print(f"FAIL  could not reach {args.url}: {error}")
            return 1
    for c in checks:
        print(
            f"{'ok  ' if c.ok else 'FAIL'}  {c.name}"
            + (f"  ({c.detail})" if c.detail and not c.ok else "")
        )
    failed = [c for c in checks if not c.ok]
    print(f"{len(checks) - len(failed)} of {len(checks)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
