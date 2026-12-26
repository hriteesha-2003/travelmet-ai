"""Destinations added through §8.8 (T-413): Mumbai and Bangkok. The check: "Audit,
dataset and 3 evaluation cases each". The datasets and their audit reports are checked
with the others (test_dataset.py); here, the cases, and that a destination stays out of
the evaluation until a person has marked it Curated (§8.8 step 5).
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]  # no stubs, as in dataset.py

from app.evaluation.cases import (
    ADDED_CASES_FILE,
    Case,
    CasesError,
    awaiting_review,
    budget_minor,
    load_added_cases,
    load_cases,
    load_long_cases,
)
from app.modules.destinations.dataset import DATA_DIR, load_dataset

CASES = load_added_cases()
THB_IN_INR = Decimal("2.7394")  # ECB, 24 Dec 2026 (docs/coverage/bangkok.md)


def test_three_cases_for_each_added_destination() -> None:
    assert [c.id for c in CASES] == [f"E{n}" for n in range(34, 40)]
    assert [c.slug for c in CASES] == ["mumbai"] * 3 + ["bangkok"] * 3
    assert {c.suite for c in CASES} == {"added"}
    assert all(c.faults is None for c in CASES)  # real services, like the quality suite


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_each_budget_level_rests_on_the_destinations_dataset(case: Case) -> None:
    dataset = load_dataset(DATA_DIR / f"{case.slug}.yaml")
    rate = THB_IN_INR if case.currency else None  # E37 plans Bangkok in rupees
    amount, currency = budget_minor(case, dataset, rate=rate)
    assert amount > 0
    assert currency == (case.currency or dataset.currency)


def write(tmp_path: Path, name: str, data: dict[str, Any]) -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def test_a_destination_waits_until_a_person_marks_it_curated(tmp_path: Path) -> None:
    case = CASES[0]
    raw = yaml.safe_load((DATA_DIR / f"{case.slug}.yaml").read_text(encoding="utf-8"))
    for status, waits in [("pending", True), ("failed", True), ("passed", False)]:
        raw["audit"]["status"] = status
        write(tmp_path, f"{case.slug}.yaml", raw)
        assert awaiting_review(case, tmp_path) is waits, status


def test_the_launch_destinations_cases_never_wait() -> None:
    assert not any(awaiting_review(c) for c in [*load_cases(), *load_long_cases()])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda cs: cs.pop(), "ids must be E34–E39"),
        (lambda cs: cs[0].update(id="E40"), "outside E01–E39"),
        (lambda cs: cs[0].update(faults={"llm": "timeout"}), "real services"),
    ],
)
def test_a_broken_case_file_is_refused(tmp_path: Path, change: Any, message: str) -> None:
    raw = yaml.safe_load(ADDED_CASES_FILE.read_text(encoding="utf-8"))
    change(raw["cases"])
    with pytest.raises(CasesError, match=message):
        load_added_cases(write(tmp_path, "added.yaml", raw))
