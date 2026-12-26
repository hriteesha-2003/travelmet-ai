"""docs/eval-report.md from an evaluation results file (§19.4 step 4, T-402).

Run from apps/api, after scripts/run_eval.py:

    .venv/bin/python scripts/eval_report.py              # the latest full run, compared
                                                          #   with the full run before it
    .venv/bin/python scripts/eval_report.py ../../eval/results/2027-01-10-abc1234.json \\
        --previous ../../eval/results/2027-01-03-def5678.json

The final run of T-414 is compared with the M2 baseline by naming both:

    .venv/bin/python scripts/eval_report.py ../../eval/results/<final>.json \\
        --previous ../../eval/results/<baseline>.json --previous-name "the M2 baseline"

A run of one suite or of chosen cases is reported only when named, so the default
report is always of a full run.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.evaluation.cases import EVAL_DIR
from app.evaluation.report import render
from app.evaluation.results import RESULTS_DIR, full_runs, read

ROOT = EVAL_DIR.parent
REPORT = ROOT / "docs" / "eval-report.md"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("results", nargs="?", type=Path, help="default: the latest full run")
    parser.add_argument("--previous", type=Path, help="default: the full run before it")
    parser.add_argument(
        "--previous-name",
        default="the previous run",
        help='what the report calls it, e.g. "the M2 baseline"',
    )
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args()

    full = [path for path, _ in full_runs()]
    current = args.results or (full[-1] if full else None)
    if current is None:
        print(
            f"No full run in {RESULTS_DIR}: run scripts/run_eval.py first, or name the "
            "results file to report on.",
            file=sys.stderr,
        )
        return 2
    previous = args.previous
    if previous is None and args.results is None and len(full) > 1:
        previous = full[-2]
    text = render(
        read(current),
        source=_shown(current),
        previous=read(previous) if previous else None,
        previous_source=_shown(previous) if previous else None,
        previous_name=args.previous_name,
    )
    args.out.write_text(text, encoding="utf-8")
    compared = f", compared with {_shown(previous)}" if previous else ""
    print(f"Wrote {args.out} from {_shown(current)}{compared}")
    return 0


def _shown(path: Path) -> str:
    """The path from the repo root, as the report links it."""
    resolved = path.resolve()
    return str(resolved.relative_to(ROOT)) if resolved.is_relative_to(ROOT) else str(resolved)


if __name__ == "__main__":
    sys.exit(main())
