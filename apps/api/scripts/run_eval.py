"""Run the evaluation (§19.4, T-402) and write eval/results/<date>-<commit>.json.

Run from apps/api. The quality suite uses the model the worker is configured with
(LLM_PROVIDER, LLM_MODEL, LLM_BASE_URL); the robustness suite needs nothing running.

    .venv/bin/python scripts/run_eval.py --record           # live services, once:
                                                             #   fills eval/fixtures
    .venv/bin/python scripts/run_eval.py                     # both suites; quality
                                                             #   replayed, 3 runs a case
    .venv/bin/python scripts/run_eval.py --suite robustness  # E19–E30 only
    .venv/bin/python scripts/run_eval.py --suite long        # E31–E33, 8–14 days
                                                             #   (TRIP-10): never in "all"
    .venv/bin/python scripts/run_eval.py --suite added       # E34–E39, destinations added
                                                             #   through §8.8 (T-413): never
                                                             #   in "all", and skipped until
                                                             #   marked Curated
    .venv/bin/python scripts/run_eval.py --cases E01,E13 --runs 1
    .venv/bin/python scripts/eval_report.py                  # then docs/eval-report.md

Recording asks the live services (Overpass, Open-Meteo, Frankfurter, OSRM) and keeps
every answer, so later runs are comparable (§19.4 step 1). Commit the fixtures with
the results they produced.

A full run writes eval/results/<date>-<commit>.json; a run of one suite or of chosen
cases adds its name, e.g. <date>-<commit>-added.json. A results file is never
overwritten: the run stops before it starts.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_DIR))  # the robustness harness lives in tests/eval

import httpx  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.evaluation.cases import (  # noqa: E402
    EVAL_DIR,
    QUALITY_RUNS,
    Case,
    Curated,
    awaiting_review,
    load_added_cases,
    load_cases,
    load_long_cases,
)
from app.evaluation.fixtures import Fixture  # noqa: E402
from app.evaluation.outcome import check  # noqa: E402
from app.evaluation.results import RESULTS_DIR, SUITES, new_results_path  # noqa: E402
from app.evaluation.runner import SEED, Environment, LiveAdapters, run_quality  # noqa: E402
from app.integrations.base import make_http_client  # noqa: E402
from app.integrations.cache import NoCache  # noqa: E402
from app.integrations.fx import FrankfurterRates  # noqa: E402
from app.integrations.places import OverpassPlaces  # noqa: E402
from app.integrations.routing import OsrmRouting  # noqa: E402
from app.integrations.weather import OpenMeteoWeather  # noqa: E402
from app.llm.embeddings import make_embedding_provider  # noqa: E402
from app.llm.factory import make_llm_provider  # noqa: E402
from app.llm.structured import REPAIR_PROMPT  # noqa: E402
from app.modules.destinations.dataset import DATA_DIR, DEFAULTS_FILE, load_dataset  # noqa: E402
from app.modules.destinations.schemas import SupportedDestination  # noqa: E402
from app.modules.embeddings.repository import MemoryVectorStore  # noqa: E402
from app.modules.embeddings.service import Embeddings  # noqa: E402
from app.planning.nodes.planner import OPTIONS  # noqa: E402
from app.planning.prompt import SYSTEM_PROMPT  # noqa: E402

FIXTURES = EVAL_DIR / "fixtures"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--suite", choices=SUITES, default="all")
    parser.add_argument("--cases", help="comma-separated ids, e.g. E01,E13")
    parser.add_argument("--runs", type=int, help=f"runs per quality case ({QUALITY_RUNS})")
    parser.add_argument("--record", action="store_true", help="ask the live services")
    parser.add_argument(
        "--live-routes", action="store_true", help="replay: ask OSRM for a route not recorded"
    )
    parser.add_argument("--gpu", help='the GPU, as you would describe it, e.g. "none"')
    args = parser.parse_args()

    wanted = set(args.cases.split(",")) if args.cases else None
    every = [*load_cases(), *load_long_cases(), *load_added_cases()]
    cases = [c for c in every if wanted is None or c.id in wanted]
    if wanted and len(cases) != len(wanted):
        print(f"Unknown case ids: {sorted(wanted - {c.id for c in cases})}", file=sys.stderr)
        return 2
    runs = args.runs or (1 if args.record else QUALITY_RUNS)
    settings = get_settings()
    commit, dirty = _commit()
    started = datetime.now(UTC).replace(microsecond=0)
    try:
        path = new_results_path(started, commit, args.suite, chosen_cases=bool(wanted))
    except FileExistsError as taken:
        print(taken, file=sys.stderr)
        return 2
    results: dict[str, Any] = {
        "schema": 1,
        "started_at": started.isoformat(),
        "commit": commit,
        "dirty": dirty,
        "suite": args.suite,  # T-414: which runs a report may compare
        "cases": sorted(wanted) if wanted else None,
        "scenarios": {c.id: c.scenario for c in cases},
    }
    robust = [c for c in cases if c.suite == "robustness" and args.suite != "quality"]
    quality = [c for c in cases if c.suite == "quality" and args.suite in ("all", "quality")]
    # TRIP-10: the long-trip cases run only when asked for, by suite or by id. So do the
    # added destinations' (T-413), and only once a person has marked them Curated.
    quality += [c for c in cases if c.suite == "long" and (args.suite == "long" or wanted)]
    quality += [c for c in cases if c.suite == "added" and (args.suite == "added" or wanted)]
    waiting = [c for c in quality if awaiting_review(c)]
    for case in waiting:
        print(f"{case.id}: {case.slug} isn't marked Curated yet (§8.8 step 5), so it waits.")
    quality = [c for c in quality if c not in waiting]
    results["skipped"] = [{"case": c.id, "reason": "not_curated"} for c in waiting]
    results["robustness"] = [_robustness(c) for c in robust]
    fixtures: dict[str, Fixture] = {}
    results["quality"], api_calls = (
        asyncio.run(_quality(quality, runs, settings, fixtures, args)) if quality else ([], None)
    )
    results["api_calls"] = api_calls
    results["config"] = _config(settings, args, fixtures, model_used=bool(quality))
    results["finished_at"] = datetime.now(UTC).replace(microsecond=0).isoformat()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    met = sum(r["passed"] for r in [*results["robustness"], *results["quality"]])
    total = len(results["robustness"]) + len(results["quality"])
    print(f"{met} of {total} runs met their expected outcome. Results: {path}")
    return 0


def _robustness(case: Case) -> dict[str, Any]:
    from tests.eval.robustness import run_case

    run = run_case(case)
    problems = check(case, run.outcome, run.dataset)
    faults = case.faults.named() if case.faults else []
    passed = not problems and run.fired == faults
    return {
        "case": case.id,
        "scenario": case.scenario,
        "passed": passed,
        "problems": problems,
        "fired": run.fired,
        "faults": faults,
    }


async def _quality(
    cases: list[Case],
    runs: int,
    settings: Settings,
    fixtures: dict[str, Fixture],
    args: argparse.Namespace,
) -> tuple[list[dict[str, Any]], dict[str, list[int]] | None]:
    async with make_http_client(settings) as http:
        cache = NoCache()  # a recording must hold what the services said, not a cache
        live = (
            LiveAdapters(
                places=OverpassPlaces(client=http, cache=cache, settings=settings),
                weather=OpenMeteoWeather(client=http, cache=cache, settings=settings),
                rates=FrankfurterRates(client=http, cache=cache, settings=settings),
                routing=OsrmRouting(client=http, cache=cache, settings=settings),
            )
            if args.record
            else None
        )

        def fixture(case: Case) -> Fixture:
            name = destination_key(case)
            if name not in fixtures:
                path = FIXTURES / f"{name}.json"
                if args.record:
                    fixtures[name] = Fixture.new(path, datetime.now(UTC))
                elif path.is_file():
                    fixtures[name] = Fixture.load(path)
                else:
                    fixtures[name] = Fixture.new(path, datetime.now(UTC))  # every ask misses
            return fixtures[name]

        # ADR 0072: the same semantic ranking as the worker, its vectors kept for the session.
        embedder = make_embedding_provider(settings, http)
        env = Environment(
            similarity=Embeddings(embedder, MemoryVectorStore(), lambda: datetime.now(UTC))
            if embedder
            else None,
            provider=lambda: make_llm_provider(settings, http),
            fixture=fixture,
            live=live,
            live_routes=OsrmRouting(client=http, cache=cache, settings=settings)
            if args.live_routes
            else None,
            supported=_supported(),
            default_radius_m=settings.places_radius_m,
        )
        records = []
        for case in cases:
            for n in range(1, runs + 1):
                record = await run_quality(case, n, env)
                print(f"{case.id} run {n}: {'met' if record['passed'] else 'NOT met'}")
                records.append(record)
        calls = env.api_calls
        api = {p: [calls.attempts[p], calls.successes[p]] for p in calls.attempts}
        return records, (api if args.record else None)


def destination_key(case: Case) -> str:
    if isinstance(case.destination, Curated):
        return case.destination.slug
    return re.sub(r"[^a-z0-9]+", "-", case.destination.place.name.casefold()).strip("-")


def _supported() -> list[SupportedDestination]:
    found = []
    for path in sorted(DATA_DIR.glob("*.yaml")):
        if path.name != DEFAULTS_FILE:
            d = load_dataset(path)
            if d.tier == "curated":
                found.append(SupportedDestination(slug=d.slug, name=d.name, country=d.country))
    return found


def _commit() -> tuple[str, bool]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=False, cwd=API_DIR
        ).stdout.strip()

    return git("rev-parse", "--short", "HEAD") or "unknown", bool(git("status", "--porcelain"))


def prompt_version() -> str:
    """The prompts and call options, hashed: any change to them is a new version."""
    text = "\n".join([SYSTEM_PROMPT, REPAIR_PROMPT, repr(OPTIONS)])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _config(
    settings: Settings, args: argparse.Namespace, fixtures: dict[str, Fixture], *, model_used: bool
) -> dict[str, Any]:
    """The run's configuration (§19.4 step 2). The model is only named when the quality
    suite ran: the robustness suite never calls it."""
    details = _model_details(settings) if model_used else {}
    return {
        "model_used": model_used,
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "embedding_model": settings.embed_model if model_used else None,  # ADR 0072
        "quantisation": details.get("quantization_level"),
        "parameter_size": details.get("parameter_size"),
        "temperature": OPTIONS.temperature,
        "seed": SEED,
        "prompt_version": prompt_version(),
        "mode": "record" if args.record else "replay",
        "fixtures": {k: f.recorded_at.isoformat() for k, f in sorted(fixtures.items())},
        "hardware": _hardware(args.gpu),
    }


def _model_details(settings: Settings) -> dict[str, Any]:
    """Ollama says how the model is quantised; other providers don't."""
    if settings.llm_provider != "ollama":
        return {}
    try:
        response = httpx.post(
            f"{settings.llm_base_url.rstrip('/')}/api/show",
            json={"model": settings.llm_model},
            timeout=10,
        )
        details = response.json().get("details", {}) if response.status_code == 200 else {}
        return details if isinstance(details, dict) else {}
    except (httpx.HTTPError, ValueError):
        return {}


def _hardware(gpu: str | None) -> dict[str, Any]:
    cpu = platform.processor() or platform.machine()
    memory = "unknown"
    try:
        info = Path("/proc/cpuinfo").read_text(encoding="utf-8")
        named = re.search(r"model name\s*:\s*(.+)", info)
        cpu = named[1].strip() if named else cpu
        total = re.search(r"MemTotal:\s*(\d+) kB", Path("/proc/meminfo").read_text())
        memory = f"{int(total[1]) / 1024**2:.1f} GiB" if total else memory
    except OSError:
        pass  # not Linux: the platform module's answer stands
    return {
        "machine": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "cpu": cpu,
        "cores": os.cpu_count(),
        "memory": memory,
        "gpu": gpu,
    }


if __name__ == "__main__":
    sys.exit(main())
