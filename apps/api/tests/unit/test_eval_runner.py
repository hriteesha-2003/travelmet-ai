"""T-402: the quality runner, its recordings, the metrics and the report.

The runner is tested with the fake model and fake services standing in for the real
ones, so these tests say the machinery works, not how good any plan is (§19.1).
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.evaluation.cases import Case, Uncurated, load_cases
from app.evaluation.fixtures import ApiCalls, Fixture, RecordedRouting, key
from app.evaluation.metrics import percentile, quality, robustness
from app.evaluation.report import fmt, render, sample
from app.evaluation.runner import Environment, Exchange, LiveAdapters, run_quality, unknown_ids
from app.integrations.routing import Point
from app.modules.destinations.schemas import SupportedDestination
from tests.unit.planning_fakes import (
    NOW,
    FakePlaces,
    FakePlanner,
    FakeRates,
    FakeRouting,
    FakeWeather,
    enough_places,
    filler,
    places_result,
)

CASES = {c.id: c for c in load_cases()}
SUPPORTED = [SupportedDestination(slug="jaipur", name="Jaipur", country="India")]


def live(places: FakePlaces | None = None) -> LiveAdapters:
    return LiveAdapters(
        places=places or FakePlaces(),
        weather=FakeWeather(),
        rates=FakeRates(),
        routing=FakeRouting(),
    )


def environment(fixture: Fixture, adapters: LiveAdapters | None) -> Environment:
    return Environment(
        provider=FakePlanner, fixture=lambda _: fixture, live=adapters, supported=SUPPORTED
    )


def run(case: Case, env: Environment, n: int = 1) -> dict[str, Any]:
    return asyncio.run(run_quality(case, n, env))


@pytest.fixture
def recorded(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    """E13 (Jaipur, impossible budget) recorded from the fake services."""
    path = tmp_path / "jaipur.json"
    record = run(CASES["E13"], environment(Fixture.new(path, NOW), live()))
    return path, record


# --- Recording and replay (§19.4 step 1) ------------------------------------------------


def test_recording_keeps_every_answer_with_its_time(recorded: tuple[Path, Any]) -> None:
    path, record = recorded
    saved = json.loads(path.read_text())
    assert saved["recorded_at"] == NOW.isoformat()
    assert {"places", "weather", "matrix", "route"} <= set(saved["answers"])
    assert record["passed"], record["problems"]
    assert record["status"] == "needs_review"


def test_a_replay_plans_the_same_trip_from_the_recording(recorded: tuple[Path, Any]) -> None:
    path, first = recorded
    again = run(CASES["E13"], environment(Fixture.load(path), None), n=2)

    assert again["passed"] and again["run"] == 2
    assert again["days"] == first["days"] and again["budget"] == first["budget"]
    assert json.loads(path.read_text())["recorded_at"] == NOW.isoformat()  # unchanged


def test_a_replay_without_the_recording_says_so(tmp_path: Path) -> None:
    record = run(CASES["E13"], environment(Fixture.new(tmp_path / "none.json", NOW), None))
    assert not record["passed"]
    assert record["error"].startswith("fixture_missing: none.json has no places answer")


def test_a_new_route_in_replay_is_the_labelled_estimate() -> None:
    fixture = Fixture.new(Path("unused.json"), NOW)
    points = [Point(lat=26.9, lon=75.8), Point(lat=26.95, lon=75.85)]
    routing = RecordedRouting(fixture, ApiCalls(), None, recording=False)
    route = asyncio.run(routing.route(points))
    assert route.approximate and route.source.reason == "route_not_recorded"
    assert fixture.get("route", key(points=points)) is None


def test_live_calls_are_counted_per_provider(tmp_path: Path) -> None:
    env = environment(Fixture.new(tmp_path / "j.json", NOW), live())
    run(CASES["E13"], env)
    assert env.api_calls.attempts["overpass"] == env.api_calls.successes["overpass"] == 1
    assert env.api_calls.attempts["osrm"] >= 1


# --- Places with no dataset: the coverage audit decides (§19.2) -------------------------


def test_an_insufficient_place_is_refused_with_its_reason(tmp_path: Path) -> None:
    thin = FakePlaces(places_result(filler("attraction", 3) + filler("food", 2, start=5000)))
    record = run(CASES["E18"], environment(Fixture.new(tmp_path / "v.json", NOW), live(thin)))
    assert record["passed"] and record["refused"] == "coverage_insufficient"


def test_a_place_in_another_tier_is_a_case_to_replace(tmp_path: Path) -> None:
    record = run(CASES["E18"], environment(Fixture.new(tmp_path / "v.json", NOW), live()))
    assert not record["passed"]
    assert record["invalid_case"] == (
        "the coverage audit says map_only, the case expects insufficient: replace it"
    )


def test_a_map_only_place_plans_with_costs_unavailable(tmp_path: Path) -> None:
    """E16: the fake places, moved to Varanasi's point, are enough for Map-only."""
    destination = CASES["E16"].destination
    assert isinstance(destination, Uncurated)
    spec = destination.place
    lat0, lon0 = 26.9124, 75.7873  # where the fakes are
    moved = [
        p.model_copy(update={"lat": spec.lat + p.lat - lat0, "lon": spec.lon + p.lon - lon0})
        for p in enough_places()
    ]
    found = places_result(moved).model_copy(update={"lat": spec.lat, "lon": spec.lon})
    env = environment(Fixture.new(tmp_path / "v.json", NOW), live(FakePlaces(found)))
    record = run(CASES["E16"], env)

    assert record["passed"], record["problems"]
    assert record["budget"]["compared"] is False and record["budget"]["level"] is None
    assert record["coverage"]["fee"][0] == 0 and record["coverage"]["weather"][0] == 3


# --- Metrics (§19.3) ----------------------------------------------------------------------


def call(attempt: int, kind: str, outcome: str, unknown: int | None = 0) -> dict[str, Any]:
    return {
        "kind": kind,
        "attempt": attempt,
        "outcome": outcome,
        "input_tokens": 900,
        "output_tokens": 300,
        "latency_ms": 5.0,
        "unknown_ids": unknown,
    }


def test_structured_output_validity_counts_attempts() -> None:
    records = [
        {"planner_calls": [call(1, "generate", "ok")]},
        {"planner_calls": [call(1, "generate", "invalid_output", 1), call(1, "repair", "ok")]},
        {"planner_calls": [call(1, "generate", "llm_timeout", None)]},  # never answered
    ]
    got = {m.key: m for m in quality(records, None)}
    assert (got["valid_first_try"].value, got["valid_first_try"].n) == (0.5, 2)
    assert got["valid_after_repair"].value == 1.0
    assert (got["hallucinated_ids"].value, got["hallucinated_ids"].n) == (round(1 / 3, 4), 3)


def test_nothing_to_measure_is_none_not_zero() -> None:
    got = {m.key: m for m in quality([{"planner_calls": []}], None)}
    assert got["budget_adherence"].value is None and got["budget_adherence"].n == 0
    assert got["coverage_description"].value is None
    assert got["api"].note.startswith("replayed")
    assert fmt(None, "share") == "not measured"


def test_percentiles_are_nearest_rank() -> None:
    assert percentile([], 50) is None
    assert percentile([4.0, 1.0, 3.0, 2.0], 50) == 2.0
    assert percentile([float(n) for n in range(1, 21)], 95) == 19.0


def test_unknown_ids_are_those_not_offered() -> None:
    payload = {
        "days": [{"candidates": [{"id": "osm:node/1"}], "meal_candidates": [{"id": "osm:node/2"}]}]
    }
    answer = {"days": [{"slots": [{"place_id": "osm:node/1"}, {"place_id": "osm:node/9"}]}]}
    assert unknown_ids(Exchange(payload, json.dumps(answer))) == 1
    assert unknown_ids(Exchange(payload, "not json")) is None


def test_recovery_success_is_the_share_of_robustness_cases_met() -> None:
    metric = robustness([{"passed": True}, {"passed": True}, {"passed": False}])
    assert (round(metric.value or 0, 4), metric.n) == (0.6667, 3)


# --- The report (§19.4 step 4) ---------------------------------------------------------


def results(records: list[dict[str, Any]], **config: Any) -> dict[str, Any]:
    return {
        "started_at": "2027-01-10T08:00:00+00:00",
        "finished_at": "2027-01-10T09:00:00+00:00",
        "commit": "abc1234",
        "dirty": False,
        "scenarios": {"E13": "Budget below minimum"},
        "config": {
            "model_used": True,
            "provider": "ollama",
            "model": "qwen3:4b",
            "quantisation": "Q4_K_M",
            "temperature": 0.2,
            "seed": 42,
            "prompt_version": "5a546c8673df",
            "mode": "replay",
            "fixtures": {"jaipur": NOW.isoformat()},
            "hardware": {"machine": "Linux", "cpu": "x86", "cores": 8, "memory": "16 GiB"},
            **config,
        },
        "quality": records,
        "robustness": [
            {
                "case": "E30",
                "scenario": "LLM timeout",
                "passed": True,
                "problems": [],
                "fired": ["llm:timeout"],
                "faults": ["llm:timeout"],
            }
        ],
        "api_calls": None,
    }


def test_the_report_states_what_ran_on_what(recorded: tuple[Path, Any]) -> None:
    _, record = recorded
    text = render(results([record]), source="eval/results/2027-01-10-abc1234.json")

    assert "Generated from [`eval/results/2027-01-10-abc1234.json`]" in text
    assert "| Model | `qwen3:4b` |" in text and "| Quantisation | Q4_K_M |" in text
    assert "| GPU | not stated |" in text
    assert "replayed recordings (recorded: jaipur 2026-12-22T09:00:00+00:00)" in text
    assert "| E13 | Budget below minimum | 1 of 1 |  |" in text
    assert "Recovery success: **100.0%** of 1 case." in text
    assert "Data-source coverage: description (V1 itineraries show no place descriptions)" in text
    assert "| E13, run 1 | not rated yet |" in text
    assert "Cost: a local model; this run reports tokens and time only" in text
    assert "| Calls | 1 (ok 1) |" in text and "| Input tokens | 900 |" in text


def test_failures_are_listed_with_where_their_trace_is(recorded: tuple[Path, Any]) -> None:
    _, record = recorded
    failed = {**record, "run": 2, "passed": False, "problems": ["status: proposed, expected x"]}
    text = render(results([record, failed]), source="eval/results/r.json")
    assert "| E13 | Budget below minimum | 1 of 2 | status: proposed, expected x |" in text
    assert "- **E13, run 2:** status: proposed, expected x. Trace: the record for E13 run 2" in text


def test_the_report_compares_with_the_previous_run(recorded: tuple[Path, Any]) -> None:
    _, record = recorded
    worse = {**record, "days": [{**d, "feasible": False} for d in record["days"]]}
    text = render(
        results([record]),
        source="eval/results/new.json",
        previous=results([worse]),
        previous_source="eval/results/old.json",
    )
    assert (
        "| Days passing every feasibility rule | 100.0% | 3 planned days | 0.0% | +100.0 pts |"
        in text
    )
    assert "Compared with [`eval/results/old.json`]" in text


def test_a_robustness_only_run_names_no_model() -> None:
    only = results([], model_used=False)
    text = render(only, source="eval/results/r.json")
    assert "| Model | none: the robustness suite uses a fake model |" in text
    assert "qwen3" not in text
    assert "Plan quality: the quality suite wasn't run." in text


def test_the_rated_sample_is_fixed_for_the_same_results(recorded: tuple[Path, Any]) -> None:
    _, record = recorded
    runs = [{**record, "run": n} for n in range(1, 13)]
    assert sample(runs) == sample(runs) and len(sample(runs)) == 10
