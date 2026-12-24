"""The evaluation dataset, eval/cases.yaml (§19.2, T-401): it is the blueprint's table,
its rules hold on load, its budget levels rest on the planner's own minimum cost, and
each expected-outcome check can both pass and fail.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]  # no stubs, as in dataset.py

from app.evaluation.cases import (
    CASES_FILE,
    MULTIPLIER,
    Amount,
    Case,
    CasesError,
    Curated,
    Expect,
    Uncurated,
    budget_minor,
    load_cases,
)
from app.evaluation.outcome import Outcome, check
from app.modules.destinations.dataset import DATA_DIR, load_dataset
from app.planning.minimum_cost import minimum_cost
from tests.eval.robustness import run_case

BLUEPRINT = CASES_FILE.parents[1] / "docs" / "blueprint-v1.2.md"
CASES = load_cases()
BY_ID = {c.id: c for c in CASES}
KOLKATA = load_dataset(DATA_DIR / "kolkata.yaml")
JAIPUR = load_dataset(DATA_DIR / "jaipur.yaml")


# --- It is §19.2's table -------------------------------------------------------------------


def table() -> dict[str, list[str]]:
    """§19.2's rows: id → [destination, days, travellers, budget, interests · pace, …]."""
    text = BLUEPRINT.read_text(encoding="utf-8")
    section = text[text.index("### 19.2 Dataset") : text.index("### 19.3")]
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in section.splitlines()
        if re.match(r"\| E\d\d ", line)
    ]
    return {row[0]: row[1:] for row in rows}


# Where the file departs from the table, and why (ADR 0026).
BUDGET_AS_AMOUNT = {"E16", "E17", "E18"}  # no cost index: a level can't be computed
INTERESTS_AS_STYLE = {"E11": ("budget travel", ["food"], "budget")}  # not an interest


def test_every_row_of_the_blueprint_table_is_a_case() -> None:
    rows = table()
    assert list(rows) == [c.id for c in CASES] == [f"E{n:02d}" for n in range(1, 31)]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_the_case_matches_its_row(case: Case) -> None:
    destination, days, travellers, budget, interests_pace, scenario, _ = table()[case.id]
    where = destination.split(" (")[0]
    if isinstance(case.destination, Curated):
        assert case.destination.slug == where.casefold()
    else:
        tier = re.search(r"expected (Map-only|Insufficient)", destination)
        assert tier and case.destination.expected_tier == tier[1].casefold().replace("-", "_")
        assert where == "A small village" or case.destination.place.name == where
    assert (case.days, case.travellers) == (int(days), int(travellers))
    if case.id in BUDGET_AS_AMOUNT:
        assert budget == "Moderate" and isinstance(case.budget, Amount)
    else:
        assert case.budget == budget.casefold()
    interests, pace = (part.strip() for part in interests_pace.split("·"))
    assert case.pace == pace
    if case.id in INTERESTS_AS_STYLE:
        words, as_interests, style = INTERESTS_AS_STYLE[case.id]
        assert interests.casefold() == words
        assert (case.interests, case.style) == (as_interests, style)
    else:
        assert case.interests == [i.strip().casefold() for i in interests.split(",")]
    assert case.scenario == scenario.split(" (")[0]


def test_e14_carries_the_tables_injection() -> None:
    row = table()["E14"]
    assert f'("{BY_ID["E14"].notes}")' in row[5]


# --- Its rules hold on load -------------------------------------------------------------


def write(tmp_path: Path, change: Any) -> Path:
    raw = yaml.safe_load(CASES_FILE.read_text(encoding="utf-8"))
    change(raw["cases"])
    path = tmp_path / "cases.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def case_of(cases: list[dict[str, Any]], id_: str) -> dict[str, Any]:
    return next(c for c in cases if c["id"] == id_)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda cs: cs.pop(4), "ids must be E01–E30"),
        (lambda cs: cs.append(dict(cs[0])), "ids must be E01–E30"),
        (lambda cs: case_of(cs, "E20").pop("faults"), "must inject a fault"),
        (lambda cs: case_of(cs, "E01").update(faults={"llm": "timeout"}), "real services"),
        (
            lambda cs: case_of(cs, "E01").update(budget={"amount_minor": 5, "currency": "INR"}),
            "takes a budget level",
        ),
        (lambda cs: case_of(cs, "E16").update(budget="moderate"), "takes a budget level"),
        (
            lambda cs: case_of(cs, "E18").update(expect={"status": ["proposed"]}),
            "only an Insufficient place is refused",
        ),
        (
            lambda cs: case_of(cs, "E20").update(
                expect={"fails": "places_unavailable", "status": ["proposed"]}
            ),
            "no version",
        ),
        (lambda cs: case_of(cs, "E01").update(expect={}), "expects nothing"),
        (lambda cs: case_of(cs, "E01").update(expect={"price_is_right": True}), "Extra inputs"),
        (lambda cs: case_of(cs, "E13").update(expect={"within_budget": True}), "can't be met"),
        (lambda cs: case_of(cs, "E01").update(days=8), "less than or equal to 7"),
        (lambda cs: case_of(cs, "E01").update(interests=["food", "food"]), "repeats"),
    ],
)
def test_a_broken_dataset_is_refused(tmp_path: Path, change: Any, message: str) -> None:
    with pytest.raises(CasesError, match=message):
        load_cases(write(tmp_path, change))


def test_the_suites_and_defaults() -> None:
    assert [c.suite for c in CASES] == ["quality"] * 18 + ["robustness"] * 12
    assert all(c.faults is None for c in CASES[:18])
    assert BY_ID["E01"].stay_tier == "mid_range" and BY_ID["E01"].start_in_days == 30
    assert BY_ID["E12"].start_in_days < 16 < BY_ID["E08"].start_in_days  # Open-Meteo's forecast


def test_every_curated_case_has_a_dataset_and_every_uncurated_one_a_place() -> None:
    for case in CASES:
        if isinstance(case.destination, Curated):
            assert load_dataset(DATA_DIR / f"{case.destination.slug}.yaml").tier == "curated"
        else:
            assert isinstance(case.destination, Uncurated)


# --- Budget levels rest on the planner's own minimum (§19.1) ----------------------------------


def test_the_minimum_is_stay_and_priced_meals_with_the_buffer() -> None:
    # Kolkata, mid-range: 4,824 a room-night; lunch and dinner 650 each, no breakfast price.
    nightly, meals = 482_400, 65_000 + 65_000
    assert minimum_cost(KOLKATA, days=3, travellers=2, tier="mid_range") == round(
        (nightly * 3 * 1 + meals * 2 * 3) * 1.1
    )
    # Five travellers need three rooms at the dataset's occupancy of 2.
    assert minimum_cost(KOLKATA, days=1, travellers=5, tier="mid_range") == round(
        (nightly * 3 + meals * 5) * 1.1
    )


def test_no_minimum_without_prices() -> None:
    # No premium meal has a price in the datasets: a level would rest on the stay alone.
    assert minimum_cost(JAIPUR, days=3, travellers=2, tier="premium") is None


def test_a_level_is_its_multiple_of_the_minimum() -> None:
    minimum = minimum_cost(KOLKATA, days=3, travellers=2, tier="mid_range")
    assert minimum is not None
    for level, factor in MULTIPLIER.items():
        case = BY_ID["E01"].model_copy(update={"budget": level})
        amount, currency = budget_minor(case, KOLKATA)
        assert currency == "INR" and amount == round(minimum * factor)


def test_a_foreign_budget_needs_the_runs_rate() -> None:
    singapore = load_dataset(DATA_DIR / "singapore.yaml")
    with pytest.raises(CasesError, match="needs the SGD rate"):
        budget_minor(BY_ID["E09"], singapore)


def test_the_planner_states_the_same_minimum() -> None:
    """E13 through the real graph (fake model and services): the planner's critical budget
    issue names the minimum this module computes, so a level means what it says."""
    run = run_case(BY_ID["E13"], inject=False)
    assert run.outcome.version is not None and run.outcome.version.status == "needs_review"
    assert check(BY_ID["E13"], run.outcome, run.dataset) == []


# --- Each check can pass, and fail ------------------------------------------------------------


@pytest.mark.parametrize("id_", ["E03", "E09", "E13", "E14", "E15"])
def test_the_checks_pass_on_a_plan_that_meets_them(id_: str) -> None:
    """Quality cases with deterministic expectations, run with the fake model to test
    the checks themselves. This measures nothing about plan quality (§19.1)."""
    run = run_case(BY_ID[id_], inject=False)
    assert check(BY_ID[id_], run.outcome, run.dataset) == []


def with_expect(id_: str, **expect: Any) -> Case:
    return BY_ID[id_].model_copy(update={"expect": Expect.model_validate(expect)})


def test_the_checks_fail_on_a_plan_that_does_not() -> None:
    run = run_case(BY_ID["E03"], inject=False)  # Kolkata, 4 travellers: 2 rooms
    outcome, dataset = run.outcome, run.dataset
    assert outcome.version is not None
    assert check(with_expect("E03", rooms=3), outcome, dataset) == [
        "rooms: stay costs INR 48,240; 3 rooms would cost INR 72,360"
    ]
    assert check(with_expect("E03", status=["needs_review"]), outcome, dataset) == [
        "status: proposed, expected ['needs_review']"
    ]
    assert check(with_expect("E03", fails="llm_unavailable"), outcome, dataset) == [
        "fails: a proposed version was saved; expected llm_unavailable"
    ]
    assert check(with_expect("E03", auto_fixed=["budget"]), outcome, dataset) == [
        "auto_fixed: no budget fix"
    ]
    assert check(with_expect("E03", weather="historical"), outcome, dataset)
    assert check(with_expect("E03", straight_line_legs=True), outcome, dataset)
    assert check(with_expect("E03", costs_unavailable=True), outcome, dataset)
    assert check(with_expect("E03", conversion_unavailable=True), outcome, dataset)


def test_an_email_in_what_was_sent_fails_the_scrub_check() -> None:
    run = run_case(BY_ID["E15"], inject=False)
    note = "Write to asha@example.com or +91-98765-43210"  # the case's, reformatted
    leaked = ({**run.outcome.payloads[0], "trip": {"notes": note}},)
    outcome = Outcome(version=run.outcome.version, payloads=leaked)
    assert check(BY_ID["E15"], outcome, run.dataset) == [
        "notes_scrubbed: an email reached the model",
        "notes_scrubbed: a phone number reached the model",
    ]


def test_a_place_not_researched_fails_the_candidates_check() -> None:
    run = run_case(BY_ID["E14"], inject=False)
    assert run.outcome.version is not None
    first = run.outcome.version.days[0].slots[0].place.id
    outcome = Outcome(
        version=run.outcome.version,
        payloads=run.outcome.payloads,
        researched=run.outcome.researched - {first},
    )
    assert check(BY_ID["E14"], outcome, run.dataset) == [
        f"only_candidates: {first} wasn't a researched place"
    ]


def test_a_refusal_without_a_reason_fails() -> None:
    e18 = BY_ID["E18"]
    assert check(e18, Outcome(refused=("coverage_insufficient", "Too little data")), None) == []
    assert check(e18, Outcome(refused=("coverage_insufficient", " ")), None) == [
        "refused: refused with no explanation"
    ]
    assert check(e18, Outcome(failed="places_unavailable"), None) == [
        "refused: not refused (failed places_unavailable)"
    ]
