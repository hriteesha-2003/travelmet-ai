"""T-215 (TRIP-10, D-24): 8–14 day trips, behind a flag that needs a documented run.

The check: the flag is on only if the run is documented. Every config in the
repository that could switch it on is read here, and each one that does must name a
results file that `long_trips.problems` finds nothing wrong with. Off, the server keeps
P0's 1–7 days everywhere a trip is made or planned.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings, get_app_settings
from app.evaluation.cases import EVAL_DIR, load_long_cases
from app.evaluation.long_trips import problems
from tests.unit.test_trips import (
    URL,
    auth,
    field_errors,
    jobs,  # noqa: F401
    trips,  # noqa: F401
    valid_body,
)
from tests.unit.test_trips import client as trips_client  # noqa: F401

ROOT = EVAL_DIR.parent
RUN = "2027-01-05-abc1234.json"
ON = Settings(
    app_env="test",
    jwt_secret=SecretStr("t" * 64),
    long_trips_enabled=True,
    long_trips_evaluation=RUN,
)


# --- The T-215 check: on only with a documented run -------------------------------------


def settings_in_repo() -> list[tuple[str, dict[str, str]]]:
    """Every place in the repository that sets the API's environment, as name → value:
    .env.example's uncommented lines, and each service's environment in Compose and CI."""
    found: list[tuple[str, dict[str, str]]] = []
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if re.match(r"^[A-Z_]+=", line)]
    found.append((".env.example", {k: v.split("#")[0].strip() for k, v in pairs}))
    compose: Any = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for name, service in (compose.get("services") or {}).items():
        found.append((f"docker-compose.yml {name}", _env(service.get("environment"))))
    ci: Any = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    for name, job in (ci.get("jobs") or {}).items():
        found.append((f"ci.yml {name}", _env(job.get("env"))))
        for step in job.get("steps") or []:
            found.append((f"ci.yml {name}: {step.get('name')}", _env(step.get("env"))))
    return found


def _env(raw: Any) -> dict[str, str]:
    if isinstance(raw, list):
        return dict(str(item).split("=", 1) for item in raw if "=" in str(item))
    return {str(k): str(v) for k, v in (raw or {}).items()}


def turned_on(env: dict[str, str]) -> bool:
    return env.get("LONG_TRIPS_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def test_the_flag_is_on_only_where_the_run_is_documented() -> None:
    places = settings_in_repo()
    assert any(name.startswith("docker-compose.yml") for name, _ in places)
    for name, env in places:
        if turned_on(env):
            run = env.get("LONG_TRIPS_EVALUATION", "")
            assert run, f"{name}: LONG_TRIPS_ENABLED without LONG_TRIPS_EVALUATION"
            assert problems(run) == [], name


def test_the_scan_would_catch_the_flag_without_a_run() -> None:
    assert turned_on({"LONG_TRIPS_ENABLED": "true"})
    assert not turned_on({"LONG_TRIPS_ENABLED": "false"}) and not turned_on({})
    assert problems("2027-01-05-0000000.json") == [
        "eval/results/2027-01-05-0000000.json is missing or isn't JSON"
    ]


def test_the_server_refuses_the_flag_without_naming_the_run() -> None:
    base: dict[str, Any] = {"app_env": "test", "jwt_secret": SecretStr("t" * 64)}
    for run in (None, "", "latest.json", "../secrets.json"):
        with pytest.raises(ValidationError, match="LONG_TRIPS_EVALUATION"):
            Settings(**base, long_trips_enabled=True, long_trips_evaluation=run)
    assert Settings(**base).max_trip_days == 7
    assert ON.max_trip_days == 14


# --- What "documented" means ------------------------------------------------------------


def documented(tmp_path: Path, **over: Any) -> tuple[Path, Path]:
    results = {
        "schema": 1,
        "dirty": False,
        "quality": [{"case": c.id, "run": 1} for c in load_long_cases()],
        **over,
    }
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / RUN).write_text(json.dumps(results), encoding="utf-8")
    report = tmp_path / "eval-report.md"
    report.write_text(
        f"# Evaluation report\n\nGenerated from [`eval/results/{RUN}`](../eval/results/{RUN})."
        "\n\n## What was run\n",
        encoding="utf-8",
    )
    return tmp_path, report


def test_a_documented_run_has_nothing_wrong(tmp_path: Path) -> None:
    eval_dir, report = documented(tmp_path)
    assert problems(RUN, eval_dir=eval_dir, report=report) == []


@pytest.mark.parametrize(
    ("over", "found"),
    [
        ({"dirty": True}, "uncommitted changes"),
        ({"quality": [{"case": "E31"}]}, "long-trip cases E32, E33"),
        ({"schema": 2}, "isn't an evaluation results file"),
    ],
)
def test_what_a_run_needs(tmp_path: Path, over: dict[str, Any], found: str) -> None:
    eval_dir, report = documented(tmp_path, **over)
    assert any(found in p for p in problems(RUN, eval_dir=eval_dir, report=report))


def test_the_report_must_come_from_that_run(tmp_path: Path) -> None:
    eval_dir, report = documented(tmp_path)
    report.write_text("# Evaluation report\n\nGenerated from something else.\n", encoding="utf-8")
    assert problems(RUN, eval_dir=eval_dir, report=report) == [
        f"docs/eval-report.md wasn't generated from {RUN}"
    ]


def test_the_long_cases_are_8_to_14_days() -> None:
    cases = load_long_cases()
    assert [c.id for c in cases] == ["E31", "E32", "E33"]
    assert {c.suite for c in cases} == {"long"}
    assert min(c.days for c in cases) == 8 and max(c.days for c in cases) == 14


# --- Off: 1–7 days; on: up to 14 ----------------------------------------------------------


def test_the_limits_say_what_the_server_allows(app: FastAPI, trips_client: TestClient) -> None:  # noqa: F811
    off = trips_client.get(f"{URL}/limits")
    assert off.status_code == 200
    assert off.json() == {"min_days": 1, "max_days": 7, "min_travellers": 1, "max_travellers": 10}
    app.dependency_overrides[get_app_settings] = lambda: ON
    assert trips_client.get(f"{URL}/limits").json()["max_days"] == 14


def test_a_long_trip_needs_the_flag(app: FastAPI, trips_client: TestClient) -> None:  # noqa: F811
    body = valid_body(days=10)
    off = trips_client.post(URL, json=body, headers=auth())
    assert field_errors(off) == {"body.days": "less_than_equal"}

    app.dependency_overrides[get_app_settings] = lambda: ON
    on = trips_client.post(URL, json=body, headers=auth())
    assert on.status_code == 201, on.text
    assert (on.json()["days"], on.json()["end_date"]) == (10, "2027-01-19")
    too_long = trips_client.post(URL, json=valid_body(days=15), headers=auth())
    assert field_errors(too_long) == {"body.days": "less_than_equal"}
