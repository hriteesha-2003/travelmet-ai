"""T-414: a results file is named by what ran and never overwritten, and the report
is made from a full run unless another is named."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.evaluation.results import (
    SUITES,
    full_runs,
    is_full_run,
    new_results_path,
    results_name,
)

STARTED = datetime(2027, 1, 10, 8, 0, tzinfo=UTC)
BASE: dict[str, Any] = {"app_env": "test", "jwt_secret": SecretStr("t" * 64)}


def test_a_full_run_has_the_name_section_19_4_gives_it() -> None:
    assert results_name(STARTED, "abc1234", "all", chosen_cases=False) == "2027-01-10-abc1234.json"


def test_a_run_of_one_suite_or_chosen_cases_says_so() -> None:
    def name(suite: str, chosen: bool = False) -> str:
        return results_name(STARTED, "abc1234", suite, chosen_cases=chosen)

    assert name("added") == "2027-01-10-abc1234-added.json"
    assert name("robustness") == "2027-01-10-abc1234-robustness.json"
    assert name("all", chosen=True) == name("long", chosen=True) == "2027-01-10-abc1234-cases.json"
    with pytest.raises(ValueError, match="unknown suite"):
        name("everything")


@pytest.mark.parametrize("chosen", [False, True])
@pytest.mark.parametrize("suite", SUITES)
def test_the_long_trip_setting_accepts_every_name_the_runner_gives(
    suite: str, chosen: bool
) -> None:
    # TRIP-10: LONG_TRIPS_EVALUATION names a results file, e.g. a run of the long suite
    run = results_name(STARTED, "abc1234", suite, chosen_cases=chosen)
    assert Settings(**BASE, long_trips_enabled=True, long_trips_evaluation=run).max_trip_days == 14


@pytest.mark.parametrize(
    "run",
    [
        "2027-01-10-abc1234-mine.json",
        "../2027-01-10-abc1234.json",
        "2027-01-10-abc1234.json.bak",
        "2027-01-10-abc1234-long-2.json",
    ],
)
def test_the_long_trip_setting_still_refuses_other_names(run: str) -> None:
    with pytest.raises(ValidationError, match="LONG_TRIPS_EVALUATION"):
        Settings(**BASE, long_trips_enabled=True, long_trips_evaluation=run)


def test_a_results_file_is_never_overwritten(tmp_path: Path) -> None:
    def path(suite: str) -> Path:
        return new_results_path(STARTED, "abc1234", suite, chosen_cases=False, results_dir=tmp_path)

    first = path("all")
    assert first == tmp_path / "2027-01-10-abc1234.json"
    first.write_text("{}", encoding="utf-8")
    with pytest.raises(FileExistsError, match="exists already. Move it away first"):
        path("all")
    # the added suite, run after it at the same commit on the same day, has its own name
    assert path("added").name == "2027-01-10-abc1234-added.json"


def write(directory: Path, name: str, started: str, **fields: Any) -> Path:
    path = directory / name
    path.write_text(json.dumps({"schema": 1, "started_at": started, **fields}), encoding="utf-8")
    return path


def test_the_default_report_is_of_a_full_run(tmp_path: Path) -> None:
    # written by the M2 runner, which didn't record the suite: a full run then
    m2 = write(tmp_path, "2027-01-03-2e1735f.json", "2027-01-03T08:00:00+00:00")
    final = write(tmp_path, "2027-01-10-abc1234.json", "2027-01-10T08:00:00+00:00", suite="all")
    write(tmp_path, "2027-01-10-abc1234-added.json", "2027-01-10T12:00:00+00:00", suite="added")
    write(
        tmp_path,
        "2027-01-11-abc1234-cases.json",
        "2027-01-11T08:00:00+00:00",
        suite="all",
        cases=["E01", "E13"],
    )
    assert [path for path, _ in full_runs(tmp_path)] == [m2, final]


def test_what_counts_as_a_full_run() -> None:
    assert is_full_run({}) and is_full_run({"suite": "all", "cases": None})
    assert not is_full_run({"suite": "robustness", "cases": None})
    assert not is_full_run({"suite": "all", "cases": ["E01"]})
