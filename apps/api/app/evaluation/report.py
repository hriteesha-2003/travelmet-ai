"""docs/eval-report.md from a results file (§19.4 step 4, T-402).

The report says what was measured, on what model and hardware, and what was not. It
has a table per metric group, the failures with where to find each run's trace, and
a comparison with the previous run. Weak results are printed as they are (§19.4).
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from app.evaluation.metrics import Metric, node_latency, quality, robustness
from app.llm.metrics import LlmSummary, summarise

Results = dict[str, Any]
RATED_PLANS = 10  # §19.3: the developer rates 10 sampled plans, 1–5
SAMPLE_SEED = 19  # the same results always sample the same plans


def fmt(value: float | None, unit: str) -> str:
    if value is None:
        return "not measured"
    if unit == "share":
        return f"{value * 100:.1f}%"
    if unit == "s":
        return f"{value:.1f} s"
    if unit == "tokens":
        return f"{value:,.0f}"
    return f"{value:.2f}"


def change(now: Metric, before: Metric | None) -> str:
    if before is None or before.value is None or now.value is None:
        return "—"
    delta = now.value - before.value
    if now.unit == "share":
        return f"{delta * 100:+.1f} pts"
    return f"{delta:+.2f}" if now.unit != "tokens" else f"{delta:+,.0f}"


def render(
    results: Results,
    *,
    source: str,
    previous: Results | None = None,
    previous_source: str | None = None,
) -> str:
    config, runs = results["config"], results.get("quality", [])
    robust = results.get("robustness", [])
    metrics = quality(runs, results.get("api_calls")) if runs else []
    before = (
        {m.key: m for m in quality(previous.get("quality", []), previous.get("api_calls"))}
        if previous and previous.get("quality")
        else {}
    )
    out: list[str] = []
    add = out.append
    add("# Evaluation report")
    add("")
    add(
        f"Generated from [`{source}`](../{source}) by `scripts/eval_report.py`. Don't edit "
        "by hand: run the evaluation again and regenerate it (§19.4)."
    )
    add("")
    add("## What was run")
    add("")
    add(f"- **When:** {results['started_at']} to {results['finished_at']}")
    add(
        f"- **Commit:** `{results['commit']}`"
        + (" (with uncommitted changes)" if results.get("dirty") else "")
    )
    add(f"- **Data:** {_mode(config)}")
    quality_ids = sorted({r["case"] for r in runs})
    add(
        f"- **Quality suite:** {len(quality_ids)} cases, {len(runs)} runs"
        if runs
        else "- **Quality suite:** not run"
    )
    add(
        f"- **Robustness suite:** {len(robust)} cases"
        if robust
        else "- **Robustness suite:** not run"
    )
    add("")
    add("## Configuration")
    add("")
    add("| Setting | Value |")
    add("| --- | --- |")
    for label, value in _configuration(config):
        add(f"| {label} | {value} |")
    add("")
    if metrics:
        add("## Quality metrics (§19.3)")
        add("")
        add("| Metric | Value | Measured over | Previous | Change |")
        add("| --- | --- | --- | --- | --- |")
        for m in metrics:
            old = before.get(m.key)
            over = f"{m.n} {m.over}" if m.n else m.over
            note = f" ({m.note})" if m.note else ""
            add(
                f"| {m.name}{note} | {fmt(m.value, m.unit)} | {over} | "
                f"{fmt(old.value, old.unit) if old else '—'} | {change(m, old)} |"
            )
        add("")
        add("Planning latency per node (seconds, over the runs that reached it):")
        add("")
        add("| Node | p50 | p95 |")
        add("| --- | --- | --- |")
        for node, (p50, p95) in node_latency(runs).items():  # in the order they ran
            add(f"| `{node}` | {fmt(p50, 's')} | {fmt(p95, 's')} |")
        add("")
        add(_cost_line(config))
        add("")
        add("### Model calls in this run (PLAT-04)")
        add("")
        add(
            "The same summary as each job's `GET /jobs/{id}/llm-calls`. Tokens are what the "
            "provider reported; calls with no count aren't in the sums."
        )
        add("")
        add(
            _calls_table(
                summarise(_Call(**_figures(c)) for r in runs for c in r.get("planner_calls", []))
            )
        )
        add("")
    if robust:
        recovery = robustness(robust)
        add("## Robustness (§19.1)")
        add("")
        cases = f"{recovery.n} case" + ("" if recovery.n == 1 else "s")
        add(f"Recovery success: **{fmt(recovery.value, 'share')}** of {cases}.")
        add("")
        add("| Case | Scenario | Result | Fault happened |")
        add("| --- | --- | --- | --- |")
        for r in robust:
            result = "passed" if r["passed"] else "; ".join(r["problems"]) or "failed"
            fired = "yes" if r["fired"] == r["faults"] else f"no ({', '.join(r['fired']) or '—'})"
            add(f"| {r['case']} | {r['scenario']} | {result} | {fired} |")
        add("")
    if runs:
        add("## Quality cases")
        add("")
        add("| Case | Scenario | Runs meeting the expected outcome | First problem |")
        add("| --- | --- | --- | --- |")
        by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in runs:
            by_case[r["case"]].append(r)
        for case, case_runs in sorted(by_case.items()):
            passed = sum(r["passed"] for r in case_runs)
            first = next((_problem(r) for r in case_runs if not r["passed"]), "")
            scenario = results.get("scenarios", {}).get(case, "")
            add(f"| {case} | {scenario} | {passed} of {len(case_runs)} | {first} |")
        add("")
        failures = [r for r in runs if not r["passed"]]
        add("## Failures")
        add("")
        if not failures:
            add("Every quality run met its expected outcome.")
        for r in failures:
            add(
                f"- **{r['case']}, run {r['run']}:** {_problem(r, every=True)}. Trace: the "
                f"record for {r['case']} run {r['run']} in [`{source}`](../{source}) "
                "(its node events, Planner calls and issues)."
            )
        add("")
        add("## Relevance, rated by the developer (subjective)")
        add("")
        picked = sample(runs)
        add(
            f"{len(picked)} plans sampled from this run (up to {RATED_PLANS}), for a 1–5 "
            "rating of how well each fits its trip (§19.3). Ratings are an opinion and are "
            "reported as one."
        )
        add("")
        add("| Plan | Rating (1–5) |")
        add("| --- | --- |")
        for r in picked:
            add(f"| {r['case']}, run {r['run']} | not rated yet |")
        add("")
    add("## What this report does not measure")
    add("")
    for line in _not_measured(results, metrics):
        add(f"- {line}")
    if previous is not None and previous_source:
        add("")
        add(f"Compared with [`{previous_source}`](../{previous_source}).")
    add("")
    return "\n".join(out)


def sample(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    planned = [r for r in runs if r.get("status")]
    picked = random.Random(SAMPLE_SEED).sample(planned, min(RATED_PLANS, len(planned)))
    return sorted(picked, key=lambda r: (r["case"], r["run"]))


def _problem(record: dict[str, Any], every: bool = False) -> str:
    if "error" in record:
        return str(record["error"])
    if "invalid_case" in record:
        return str(record["invalid_case"])
    problems = record.get("problems") or ["failed"]
    return "; ".join(problems) if every else problems[0]


def _mode(config: dict[str, Any]) -> str:
    if not config.get("model_used"):
        return "no recorded data: the robustness suite plans made-up places with fake services"
    recorded = config.get("fixtures") or {}
    if config.get("mode") == "record":
        return "live services, recorded as this run's fixtures"
    when = ", ".join(f"{k} {v}" for k, v in sorted(recorded.items())) or "none"
    return f"replayed recordings (recorded: {when})"


def _configuration(config: dict[str, Any]) -> list[tuple[str, str]]:
    hardware = config.get("hardware") or {}
    machine = [
        ("Machine", hardware.get("machine", "unknown")),
        ("CPU", f"{hardware.get('cpu', 'unknown')}, {hardware.get('cores', '?')} cores"),
        ("Memory", hardware.get("memory", "unknown")),
        ("GPU", hardware.get("gpu") or "not stated"),
    ]
    if not config.get("model_used"):
        return [("Model", "none: the robustness suite uses a fake model"), *machine]
    return [
        ("Provider", config.get("provider", "unknown")),
        ("Model", f"`{config.get('model', 'unknown')}`"),
        ("Quantisation", config.get("quantisation") or "not reported"),
        ("Parameters", config.get("parameter_size") or "not reported"),
        ("Temperature", str(config.get("temperature"))),
        ("Seed", str(config.get("seed"))),
        ("Prompt version", f"`{config.get('prompt_version')}`"),
        *machine,
    ]


def _cost_line(config: dict[str, Any]) -> str:
    if config.get("provider") == "ollama":
        return "Cost: a local model; this run reports tokens and time only (§19.3)."
    return (
        "Cost: not computed. It is tokens × the provider's price, and no price is "
        "recorded with this run."
    )


def _not_measured(results: Results, metrics: list[Metric]) -> list[str]:
    lines = [
        f"{m.name}: {m.note or 'nothing to measure in this run'}."
        for m in metrics
        if m.value is None
    ]
    runs = results.get("quality", [])
    skipped = [r for r in runs if "error" in r or "invalid_case" in r]
    if skipped:
        lines.append(
            f"{len(skipped)} quality runs didn't plan (missing recording or a case to "
            "replace); they are listed under Failures and left out of the metrics."
        )
    if not runs:
        lines.append("Plan quality: the quality suite wasn't run.")
    if not results.get("robustness"):
        lines.append("Recovery: the robustness suite wasn't run.")
    lines.append(
        "Robustness results measure recovery from failures, with a fake model that "
        "answers well unless told otherwise; they say nothing about plan quality."
    )
    return lines


@dataclass(frozen=True)
class _Call:
    outcome: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float


def _figures(call: dict[str, Any]) -> dict[str, Any]:
    return {k: call[k] for k in ("outcome", "input_tokens", "output_tokens", "latency_ms")}


def _calls_table(summary: LlmSummary) -> str:
    outcomes = ", ".join(f"{k} {v}" for k, v in summary.outcomes.items()) or "none"
    rows = [
        ("Calls", f"{summary.calls} ({outcomes})"),
        ("Answered by the model", str(summary.answered)),
        ("Input tokens", f"{summary.input_tokens:,}"),
        ("Output tokens", f"{summary.output_tokens:,}"),
        ("Calls with no token count", str(summary.calls_without_tokens)),
        ("Time in model calls", fmt(summary.latency_ms / 1000, "s")),
        ("Call latency, p50", fmt(_seconds(summary.latency_p50_ms), "s")),
        ("Call latency, p95", fmt(_seconds(summary.latency_p95_ms), "s")),
    ]
    return "\n".join(["| | |", "| --- | --- |", *(f"| {a} | {b} |" for a, b in rows)])


def _seconds(ms: float | None) -> float | None:
    return None if ms is None else ms / 1000
