"""The robustness suite, E19–E30 (§19.1, T-401 check: "Robustness cases run in CI").

Each case runs through the real planning graph with its fault injected
(tests/eval/robustness.py) and must end in its expected outcome, with its fault really
having happened. Its control, the same trip with nothing going wrong, must not show
what the case expects of the fault, so a case can't pass whatever the fault does.
"""

import pytest

from app.evaluation.cases import Case, Expect, load_cases
from app.evaluation.outcome import check
from tests.eval.robustness import run_case

CASES = [c for c in load_cases() if c.suite == "robustness"]
# What a fault is the cause of; the control must not show it.
CAUSED_BY_FAULT = (
    "fails",
    "auto_fixed",
    "repaired",
    "straight_line_legs",
    "weather",
    "conversion_unavailable",
)


def name(case: Case) -> str:
    return case.id


def test_the_suite_is_e19_to_e30() -> None:
    assert [c.id for c in CASES] == [f"E{n}" for n in range(19, 31)]


@pytest.mark.parametrize("case", CASES, ids=name)
def test_the_case_ends_in_its_expected_outcome(case: Case) -> None:
    run = run_case(case)

    assert case.faults is not None
    assert run.fired == case.faults.named(), "the fault never happened"
    assert check(case, run.outcome, run.dataset) == []


@pytest.mark.parametrize("case", CASES, ids=name)
def test_without_its_fault_the_trip_plans_cleanly(case: Case) -> None:
    control = run_case(case, inject=False)
    outcome = control.outcome

    assert control.fired == []
    assert outcome.failed is None and outcome.version is not None
    assert outcome.version.status == "proposed"
    assert [result for _, result in outcome.llm_calls] == ["ok"]
    expected = case.expect.model_dump(exclude_none=True)
    for key in (k for k in CAUSED_BY_FAULT if k in expected):
        alone = case.model_copy(update={"expect": Expect.model_validate({key: expected[key]})})
        assert check(alone, outcome, control.dataset), f"{key} holds without the fault"
