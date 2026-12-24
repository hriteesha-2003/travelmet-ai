"""TRIP-10 (T-215): 8–14 day trips may be switched on only after a documented run.

"Documented" means, for the results file LONG_TRIPS_EVALUATION names:

- it is in eval/results/, a results file (`schema` 1) from a clean checkout;
- it ran every long-trip case (eval/long-trips.yaml, E31–E33) at least once;
- docs/eval-report.md was generated from it (its first line names the file).

Whether the numbers are good enough is a decision, recorded with the run (§19.4 step
5, ADR 0055); this only makes sure there is a run to decide on. CI checks every config
in the repository that could switch the flag on (tests/unit/test_long_trips.py).
"""

import json
from pathlib import Path
from typing import Any

from app.evaluation.cases import EVAL_DIR, load_long_cases

REPORT = EVAL_DIR.parent / "docs" / "eval-report.md"


def problems(results_name: str, *, eval_dir: Path = EVAL_DIR, report: Path = REPORT) -> list[str]:
    """What keeps `results_name` from being a documented long-trip run; [] when nothing."""
    path = eval_dir / "results" / results_name
    try:
        results: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [f"eval/results/{results_name} is missing or isn't JSON"]
    found: list[str] = []
    if not isinstance(results, dict) or results.get("schema") != 1:
        return [f"eval/results/{results_name} isn't an evaluation results file"]
    if results.get("dirty", True):
        found.append("the run had uncommitted changes: run it from a clean checkout")
    ran = {r.get("case") for r in results.get("quality", []) if isinstance(r, dict)}
    missing = [c.id for c in load_long_cases() if c.id not in ran]
    if missing:
        found.append(f"the run didn't plan the long-trip cases {', '.join(missing)}")
    try:
        text = report.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if f"eval/results/{results_name}" not in text.split("\n## ", 1)[0]:
        found.append(f"docs/eval-report.md wasn't generated from {results_name}")
    return found
