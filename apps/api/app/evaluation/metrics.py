"""§19.3's metrics, from a results file (T-402). Pure functions over the run records
app/evaluation/runner.py writes, so a report can be made again from old results.

A metric with nothing to measure is None, never 0: "not measured" and "measured as
zero" must not look alike in the report.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean
from typing import Any

Record = dict[str, Any]


@dataclass(frozen=True)
class Metric:
    key: str
    name: str
    value: float | None  # None: nothing to measure
    unit: str  # "share", "ids/call", "s", "ratio", "tokens"
    n: int  # what it was measured over
    over: str  # what n counts, e.g. "Planner attempts"
    note: str = ""


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least p% at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def _attempts(records: list[Record]) -> list[list[Record]]:
    """Each Planner attempt's calls (an answer and maybe its repair), every run."""
    attempts = []
    for r in records:
        by_attempt: dict[int, list[Record]] = defaultdict(list)
        for call in r.get("planner_calls", []):
            by_attempt[call["attempt"]].append(call)
        attempts += list(by_attempt.values())
    return attempts


ANSWERED = ("ok", "invalid_output", "truncated")  # the model answered, well or not


def quality(records: list[Record], api_calls: dict[str, list[int]] | None) -> list[Metric]:
    ran = [r for r in records if "error" not in r and "invalid_case" not in r]
    planned = [r for r in ran if r.get("status")]
    answered = [a for a in _attempts(ran) if a[0]["outcome"] in ANSWERED]
    first_ok = sum(a[0]["outcome"] == "ok" for a in answered)
    repaired_ok = sum(any(c["outcome"] == "ok" for c in a) for a in answered)
    calls = [c for r in ran for c in r.get("planner_calls", []) if c["unknown_ids"] is not None]
    budgeted = [
        r
        for r in planned
        if r["budget"]["level"] in ("tight", "moderate", "generous") and r["budget"]["compared"]
    ]
    days = [d for r in planned for d in r["days"]]
    shares = [d["travel_share"] for d in days if d["travel_share"] is not None]
    ratios = [d["route_ratio"] for d in days if d["route_ratio"] is not None]
    critical = [r for r in ran if r.get("first_draft_critical")]
    relevance = [r["relevance"] for r in planned if r.get("relevance")]
    totals = [r["latency_s"]["total"] for r in ran if r.get("latency_s")]
    tokens_in = [_tokens(r, "input_tokens") for r in ran if r.get("planner_calls")]
    tokens_out = [_tokens(r, "output_tokens") for r in ran if r.get("planner_calls")]

    metrics = [
        Metric(
            "valid_first_try",
            "Structured output valid on the first try",
            share(first_ok, len(answered)),
            "share",
            len(answered),
            "Planner attempts answered",
        ),
        Metric(
            "valid_after_repair",
            "Structured output valid after its repair",
            share(repaired_ok, len(answered)),
            "share",
            len(answered),
            "Planner attempts answered",
        ),
        Metric(
            "hallucinated_ids",
            "Unknown place ids per Planner call",
            round(mean(c["unknown_ids"] for c in calls), 4) if calls else None,
            "ids/call",
            len(calls),
            "Planner calls with a readable answer",
        ),
        Metric(
            "budget_adherence",
            "Plans within budget (budget at or above the minimum)",
            share(sum(bool(r["budget"]["within"]) for r in budgeted), len(budgeted)),
            "share",
            len(budgeted),
            "plans with a tight, moderate or generous budget, compared",
        ),
        Metric(
            "schedule_feasibility",
            "Days passing every feasibility rule",
            share(sum(d["feasible"] for d in days), len(days)),
            "share",
            len(days),
            "planned days",
        ),
        Metric(
            "travel_share",
            "Mean travel share of a day's active time",
            round(mean(shares), 4) if shares else None,
            "share",
            len(shares),
            "planned days with stops",
        ),
        Metric(
            "route_ratio",
            "Route length ÷ shortest ordering of the same stops",
            round(mean(ratios), 4) if ratios else None,
            "ratio",
            len(ratios),
            "days of 2–8 stops",
            "1.0 is the shortest; days over 8 stops aren't computed",
        ),
        Metric(
            "revision_success",
            "Drafts with a critical issue that end proposed",
            share(sum(r.get("status") == "proposed" for r in critical), len(critical)),
            "share",
            len(critical),
            "first drafts with a critical issue",
        ),
        Metric(
            "relevance",
            "Sights whose 'why' tag is a trip interest the place serves",
            share(sum(x["matched"] for x in relevance), sum(x["of"] for x in relevance)),
            "share",
            sum(x["of"] for x in relevance),
            "planned sights",
            "automatic; the developer's 1–5 ratings have their own section",
        ),
    ]
    for category in ("cost", "fee", "weather", "route"):
        known = sum(r["coverage"][category][0] for r in planned if r.get("coverage"))
        shown = sum(r["coverage"][category][1] for r in planned if r.get("coverage"))
        metrics.append(
            Metric(
                f"coverage_{category}",
                f"Data-source coverage: {category}",
                share(known, shown),
                "share",
                shown,
                f"{category} fields shown",
            )
        )
    metrics.append(
        Metric(
            "coverage_description",
            "Data-source coverage: description",
            None,
            "share",
            0,
            "description fields shown",
            "evaluation runs plan without Wikipedia, so no stop has one to count",
        )
    )
    for provider, (attempts, successes) in sorted((api_calls or {}).items()):
        metrics.append(
            Metric(
                f"api_{provider}",
                f"External API success rate: {provider}",
                share(successes, attempts),
                "share",
                attempts,
                "live calls",
            )
        )
    if not api_calls:
        metrics.append(
            Metric(
                "api",
                "External API success rate",
                None,
                "share",
                0,
                "live calls",
                "replayed from recordings: no live calls were made",
            )
        )
    metrics += [
        Metric(
            "latency_p50", "Planning latency, p50", percentile(totals, 50), "s", len(totals), "runs"
        ),
        Metric(
            "latency_p95", "Planning latency, p95", percentile(totals, 95), "s", len(totals), "runs"
        ),
        Metric(
            "tokens_in",
            "Input tokens per generation (mean)",
            round(mean(tokens_in), 1) if tokens_in else None,
            "tokens",
            len(tokens_in),
            "generations",
        ),
        Metric(
            "tokens_out",
            "Output tokens per generation (mean)",
            round(mean(tokens_out), 1) if tokens_out else None,
            "tokens",
            len(tokens_out),
            "generations",
        ),
    ]
    return metrics


def _tokens(record: Record, field: str) -> int:
    return sum(c[field] or 0 for c in record["planner_calls"])


def node_latency(records: list[Record]) -> dict[str, tuple[float | None, float | None]]:
    """p50 and p95 seconds per graph node, over the runs that reached it."""
    spent: dict[str, list[float]] = defaultdict(list)
    for r in records:
        for node, seconds in (r.get("latency_s") or {}).get("nodes", {}).items():
            spent[node].append(seconds)
    return {n: (percentile(v, 50), percentile(v, 95)) for n, v in spent.items()}


def robustness(records: list[Record]) -> Metric:
    return Metric(
        "recovery_success",
        "Robustness cases ending in their expected outcome",
        share(sum(r["passed"] for r in records), len(records)),
        "share",
        len(records),
        "robustness cases",
    )
