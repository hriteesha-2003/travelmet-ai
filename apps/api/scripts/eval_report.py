"""docs/eval-report.md from an evaluation results file (§19.4 step 4, T-402).

Run from apps/api, after scripts/run_eval.py:

    .venv/bin/python scripts/eval_report.py              # the latest results, compared
                                                          #   with the run before it
    .venv/bin/python scripts/eval_report.py ../../eval/results/2027-01-10-abc1234.json \\
        --previous ../../eval/results/2027-01-03-def5678.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.evaluation.cases import EVAL_DIR
from app.evaluation.report import render

ROOT = EVAL_DIR.parent
RESULTS = EVAL_DIR / "results"
REPORT = ROOT / "docs" / "eval-report.md"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("results", nargs="?", type=Path, help="default: the latest run")
    parser.add_argument("--previous", type=Path, help="default: the run before it")
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args()

    ordered = sorted(RESULTS.glob("*.json"), key=lambda p: _read(p)["started_at"])
    current = args.results or (ordered[-1] if ordered else None)
    if current is None:
        print(f"No results in {RESULTS}: run scripts/run_eval.py first.", file=sys.stderr)
        return 2
    previous = args.previous
    if previous is None and args.results is None and len(ordered) > 1:
        previous = ordered[-2]
    text = render(
        _read(current),
        source=_shown(current),
        previous=_read(previous) if previous else None,
        previous_source=_shown(previous) if previous else None,
    )
    args.out.write_text(text, encoding="utf-8")
    print(f"Wrote {args.out} from {_shown(current)}")
    return 0


def _read(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _shown(path: Path) -> str:
    """The path from the repo root, as the report links it."""
    resolved = path.resolve()
    return str(resolved.relative_to(ROOT)) if resolved.is_relative_to(ROOT) else str(resolved)


if __name__ == "__main__":
    sys.exit(main())
