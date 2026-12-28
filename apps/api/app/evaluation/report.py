"""docs/eval-report.md from a results file (§19.4 step 4, T-402).

The report says what was measured, on what model and hardware, and what was not. It
has a table per metric group, the failures with where to find each run's trace, and
a comparison with an earlier run: the previous one, or a named one such as the M2
baseline (T-414). The comparison covers only the cases both runs have, and says when
something besides the code changed. Weak results are printed as they are (§19.4).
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
NOT_RUN = {"not_curated": "the destination isn't marked Curated yet (§8.8 step 5)"}

# What must match for a change between two runs to be the code's (§19.4 step 2). The
# prompt version is the code's own, so it may differ.
SETTINGS = (
    ("provider", "Provider"),
    ("model", "Model"),
    ("embedding_model", "Embedding model"),
    ("quantisation", "Quantisation"),
    ("parameter_size", "Parameters"),
    ("temperature", "Temperature"),
    ("seed", "Seed"),
    ("mode", "Data"),
    ("fixtures", "Recordings"),
)
MACHINE = (
    ("machine", "Machine"),
    ("cpu", "CPU"),
    ("cores", "Cores"),
    ("memory", "Memory"),
    ("gpu", "GPU"),
)
PROMPT = "Prompt version"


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
    previous_name: str = "the previous run",
) -> str:
    config, runs = results["config"], results.get("quality", [])
    robust = results.get("robustness", [])
    metrics = quality(runs, results.get("api_calls")) if runs else []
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
    if results.get("suite"):  # results files from before T-414 don't say
        add(f"- **Asked for:** {_asked(results)}")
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
    for reason, ids in _not_run(results).items():
        add(f"- **Not run:** {', '.join(ids)}: {NOT_RUN.get(reason, reason)}")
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
        add("| Metric | Value | Measured over |")
        add("| --- | --- | --- |")
        for m in metrics:
            over = f"{m.n} {m.over}" if m.n else m.over
            note = f" ({m.note})" if m.note else ""
            add(f"| {m.name}{note} | {fmt(m.value, m.unit)} | {over} |")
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
    if previous is not None:
        out += compared(
            results, previous, source=previous_source or "the earlier run", name=previous_name
        )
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
    add("")
    return "\n".join(out)


def sample(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    planned = [r for r in runs if r.get("status")]
    picked = random.Random(SAMPLE_SEED).sample(planned, min(RATED_PLANS, len(planned)))
    return sorted(picked, key=lambda r: (r["case"], r["run"]))


def compared(now: Results, then: Results, *, source: str, name: str) -> list[str]:
    """This run beside an earlier one (§19.4 step 4; T-414: the M2 baseline). Only the
    cases both have are compared, each side over its own runs of them."""
    out = [f"## Compared with {name}", ""]
    out.append(
        f"The earlier run: [`{source}`](../{source}), commit `{then['commit']}`"
        + (" (with uncommitted changes)" if then.get("dirty") else "")
        + f", started {then['started_at']}. This run: commit `{now['commit']}`"
        + (" (with uncommitted changes)" if now.get("dirty") else "")
        + "."
    )
    out.append("")
    out += _settings_compared(now["config"], then["config"])
    renamed = sorted(
        case
        for case, scenario in (now.get("scenarios") or {}).items()
        if (then.get("scenarios") or {}).get(case, scenario) != scenario
    )
    if renamed:
        out += [
            f"Cases whose scenario changed between the runs, so compare them with care: "
            f"{', '.join(renamed)}.",
            "",
        ]
    out += _quality_compared(now, then)
    out += _robustness_compared(now, then)
    return out


def _settings_compared(now: dict[str, Any], then: dict[str, Any]) -> list[str]:
    if not (now.get("model_used") and then.get("model_used")):
        return [
            "Model settings aren't compared: only a quality run uses the model. The "
            "robustness suite is deterministic, so its results differ only by the code.",
            "",
        ]
    differ = [
        (label, then.get(key), now.get(key))
        for key, label in (*SETTINGS, ("prompt_version", PROMPT))
        if then.get(key) != now.get(key)
    ]
    then_hw, now_hw = then.get("hardware") or {}, now.get("hardware") or {}
    differ += [
        (label, then_hw.get(key), now_hw.get(key))
        for key, label in MACHINE
        if then_hw.get(key) != now_hw.get(key)
    ]
    if not differ:
        return ["Same model, settings, machine, recordings and prompt.", ""]
    out = ["| Setting | Before | This run |", "| --- | --- | --- |"]
    out += [f"| {label} | {_setting(a)} | {_setting(b)} |" for label, a, b in differ]
    out.append("")
    others = [label for label, _, _ in differ if label != PROMPT]
    out.append(
        f"**Not like for like:** {', '.join(others)} changed as well as the code, so a "
        "change below can't be put down to the code alone."
        if others
        else "Only the prompt changed, and it is part of the code: same model, settings, "
        "machine and recordings."
    )
    out.append("")
    return out


def _quality_compared(now: Results, then: Results) -> list[str]:
    now_runs, then_runs = now.get("quality", []), then.get("quality", [])
    now_ids, then_ids = {r["case"] for r in now_runs}, {r["case"] for r in then_runs}
    shared = sorted(now_ids & then_ids)
    out = ["### Quality", ""]
    if not shared:
        why = (
            "neither run planned with the model"
            if not now_ids and not then_ids
            else "the runs have no quality case in common"
        )
        return [*out, f"Not compared: {why}.", ""]
    out.append(f"Over the {_count(len(shared), 'quality case')} both runs have: {_span(shared)}.")
    if now_ids - then_ids:
        out.append(f"Only in this run, so not compared: {_span(sorted(now_ids - then_ids))}.")
    if then_ids - now_ids:
        out.append(f"Only in the earlier run: {_span(sorted(then_ids - now_ids))}.")
    out.append("")
    before = {m.key: m for m in quality([r for r in then_runs if r["case"] in shared], None)}
    after = quality([r for r in now_runs if r["case"] in shared], None)
    out += [
        "| Metric | Before | This run | Change | Measured over (before / this run) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for m in after:
        if m.key.startswith("api"):
            continue  # how the services did on the day, not the code; see below
        old = before.get(m.key)
        out.append(
            f"| {m.name} | {fmt(old.value, old.unit) if old else 'not measured'} | "
            f"{fmt(m.value, m.unit)} | {change(m, old)} | {old.n if old else 0} / {m.n} {m.over} |"
        )
    out.append("")
    if now.get("api_calls") or then.get("api_calls"):
        out += [
            "External API success rates aren't compared: they describe the services on the "
            "day of each run, not the code.",
            "",
        ]
    scenarios = now.get("scenarios") or {}
    out += [
        "Runs meeting the expected outcome:",
        "",
        "| Case | Scenario | Before | This run |",
        "| --- | --- | --- | --- |",
    ]
    for case in shared:
        a = [r for r in then_runs if r["case"] == case]
        b = [r for r in now_runs if r["case"] == case]
        out.append(
            f"| {case} | {scenarios.get(case, '')} | {sum(r['passed'] for r in a)} of "
            f"{len(a)} | {sum(r['passed'] for r in b)} of {len(b)} |"
        )
    out.append("")
    return out


def _robustness_compared(now: Results, then: Results) -> list[str]:
    after = {r["case"]: r for r in now.get("robustness", [])}
    before = {r["case"]: r for r in then.get("robustness", [])}
    shared = sorted(after.keys() & before.keys())
    out = ["### Robustness", ""]
    if not shared:
        why = (
            "neither run had the robustness suite"
            if not after and not before
            else "the runs have no robustness case in common"
        )
        return [*out, f"Not compared: {why}.", ""]
    then_m = robustness([before[c] for c in shared])
    now_m = robustness([after[c] for c in shared])
    out.append(
        f"Recovery success over the {_count(len(shared), 'robustness case')} both ran: "
        f"{fmt(then_m.value, 'share')} before, {fmt(now_m.value, 'share')} in this run "
        f"({change(now_m, then_m)})."
    )
    changed = [c for c in shared if before[c]["passed"] != after[c]["passed"]]
    if not changed:
        out += ["No case changed its result.", ""]
        return out
    out += ["", "| Case | Scenario | Before | This run |", "| --- | --- | --- | --- |"]
    for c in changed:
        out.append(
            f"| {c} | {after[c]['scenario']} | {_outcome(before[c])} | {_outcome(after[c])} |"
        )
    out.append("")
    return out


def _outcome(record: dict[str, Any]) -> str:
    if record["passed"]:
        return "passed"
    if record["problems"]:
        return "failed: " + "; ".join(record["problems"])
    return "failed: the fault didn't happen"


def _count(n: int, thing: str) -> str:
    return f"{n} {thing}" + ("" if n == 1 else "s")


def _setting(value: Any) -> str:
    if value is None:
        return "not reported"
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in sorted(value.items())) or "none"
    return str(value)


def _span(ids: list[str]) -> str:
    """E01–E18 when the ids run without a gap, else each one."""
    numbers = [int(i[1:]) for i in ids]
    if len(ids) > 2 and numbers == list(range(numbers[0], numbers[0] + len(ids))):
        return f"{ids[0]}–{ids[-1]}"
    return ", ".join(ids)


def _asked(results: Results) -> str:
    if results.get("cases"):
        return "cases " + ", ".join(results["cases"])
    if results["suite"] == "all":
        return "the default run, the quality and robustness suites"
    return f"the {results['suite']} suite"


def _not_run(results: Results) -> dict[str, list[str]]:
    held: dict[str, list[str]] = defaultdict(list)
    for skipped in results.get("skipped", []):
        held[skipped["reason"]].append(skipped["case"])
    return held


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
