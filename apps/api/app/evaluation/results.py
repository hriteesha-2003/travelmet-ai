"""Results files in eval/results/ (§19.4 step 3): how they are named, and which ones
a report is made from by default (T-414).

A full run, every case of the default run, is `<date>-<commit>.json` as §19.4 names
it. A run of one suite or of chosen cases says so, `<date>-<commit>-long.json`, so it
never takes the name of a full run of the same commit and day.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.evaluation.cases import EVAL_DIR

RESULTS_DIR = EVAL_DIR / "results"
SUITES = ("all", "quality", "robustness", "long", "added")
Results = dict[str, Any]


def results_name(started: datetime, commit: str, suite: str, *, chosen_cases: bool) -> str:
    if suite not in SUITES:
        raise ValueError(f"unknown suite {suite!r}")
    tail = "-cases" if chosen_cases else "" if suite == "all" else f"-{suite}"
    return f"{started.date().isoformat()}-{commit}{tail}.json"


def new_results_path(
    started: datetime,
    commit: str,
    suite: str,
    *,
    chosen_cases: bool,
    results_dir: Path = RESULTS_DIR,
) -> Path:
    """Where a new run's results go. A results file is never overwritten, so the runner
    asks before it starts, not after an hour of planning."""
    path = results_dir / results_name(started, commit, suite, chosen_cases=chosen_cases)
    if path.exists():
        raise FileExistsError(
            f"{path} exists already. Move it away first, or commit and run at the new commit."
        )
    return path


def is_full_run(results: Results) -> bool:
    """Every case of the default run. Files written before T-414 don't say which suite
    they ran, so they count as full runs, as the runner then wrote them."""
    return results.get("suite", "all") == "all" and not results.get("cases")


def read(path: Path) -> Results:
    data: Results = json.loads(path.read_text(encoding="utf-8"))
    return data


def full_runs(results_dir: Path = RESULTS_DIR) -> list[tuple[Path, Results]]:
    """The full runs in `results_dir`, oldest first."""
    runs = [(p, read(p)) for p in results_dir.glob("*.json")]
    return sorted((r for r in runs if is_full_run(r[1])), key=lambda r: r[1]["started_at"])
