"""Spike: can the local model act as the Planner fast enough? (blueprint §28 A-08, A-09)

A-08: Ollama's JSON-schema constrained output works with the chosen model.
A-09: this machine runs a 7-8B model fast enough for development.
      Pass mark agreed for this spike: <= 120 s per Planner call.

Sends a Planner-sized prompt (shape from blueprint §10.3: 3 days, 30 FAKE
candidate places with IDs) to Ollama with the output schema in `format`,
runs it 3 times, and reports seconds per run and whether each reply validated.

All place data below is invented test data, not real places.

Usage:  python spikes/model_speed.py
Env:    LLM_MODEL (default qwen3:8b), LLM_BASE_URL (default http://127.0.0.1:11434),
        LLM_TIMEOUT_S (default 600), RUNS (default 3)
"""

import json
import os
import sys
import time
import urllib.request
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

MODEL = os.environ.get("LLM_MODEL", "qwen3:8b")
BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
TIMEOUT_S = float(os.environ.get("LLM_TIMEOUT_S", "600"))
RUNS = int(os.environ.get("RUNS", "3"))
PASS_SECONDS = 120.0


# --- Output schema (blueprint §10.3, "Output, validated by Pydantic") --------


class Slot(BaseModel):
    slot: Literal["morning", "afternoon", "evening"]
    place_id: str
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")  # "HH:MM"
    why_tag: str
    why: str = Field(max_length=160)


class Day(BaseModel):
    day: int = Field(ge=1)
    title: str = Field(max_length=60)
    slots: list[Slot] = Field(min_length=1)


class PlannerOutput(BaseModel):
    days: list[Day]


# --- Fake Planner input (blueprint §10.3 "Input, built by Python") -----------

CATEGORIES = [
    ("fort", ["history"], 120, False),
    ("museum", ["history", "art"], 90, True),
    ("market", ["food", "shopping"], 60, False),
    ("temple", ["history", "culture"], 45, False),
    ("gallery", ["art"], 60, True),
    ("park", ["nature"], 45, False),
    ("palace", ["history"], 90, True),
]
CUISINES = ["bengali", "street food", "vegetarian"]


def build_input(run: int = 1) -> dict:
    """3 days x (7 attractions + 3 meal places) = 30 fake candidates.

    `run` changes the trip note, which sits near the start of the prompt, so
    Ollama cannot reuse the previous run's cached prompt and every run pays
    the full prompt-reading cost, like a real Planner call would.
    """
    days = []
    for d in range(1, 4):
        candidates = [
            {
                "id": f"osm:way/{d}0{i}",
                "name": f"Test {cat.title()} {d}-{i}",
                "category": cat,
                "interest_tags": tags,
                "visit_min": visit,
                "cost_band": ["free", "low", "medium"][i % 3],
                "open": "09:30-17:00" if cat in ("fort", "museum", "palace", "gallery") else "06:00-21:00",
                "indoor": indoor,
            }
            for i, (cat, tags, visit, indoor) in enumerate(CATEGORIES, start=1)
        ]
        meals = [
            {"id": f"osm:node/{d}5{j}", "name": f"Test Eatery {d}-{j}", "cuisine": cuisine}
            for j, cuisine in enumerate(CUISINES, start=1)
        ]
        days.append(
            {
                "day": d,
                "date": f"2027-01-{13 + d}",
                "weather_hint": "rain likely after 14:00" if d == 2 else "dry",
                "candidates": candidates,
                "meal_candidates": meals,
            }
        )
    return {
        "trip": {
            "days": 3,
            "travellers": 2,
            "pace": "balanced",
            "style": "cultural",
            "interests": ["history", "food"],
            "notes": f"We like quiet mornings. (spike run {run})",
        },
        "rules": {
            "slots": ["morning", "afternoon", "evening"],
            "day_window": ["09:00", "21:00"],
            "max_activity_minutes": 300,
        },
        "days": days,
    }


SYSTEM_PROMPT = (
    "You are the Planner for a travel itinerary app. For each day, choose and order "
    "places ONLY from that day's candidates and meal_candidates, using their exact id "
    "as place_id. Use each place at most once in the whole trip. Fill the morning, "
    "afternoon and evening slots (a slot may appear more than once per day) within "
    "day_window, and prefer indoor places when the weather hint mentions rain. "
    "why_tag must be one of the trip interests. why is one short sentence with no "
    "numbers, prices or superlatives. Never invent places, prices, distances or "
    "opening hours. Reply with JSON only."
)


# --- Checks -------------------------------------------------------------------


def content_issues(plan: PlannerOutput, planner_input: dict) -> list[str]:
    """A small preview of the deterministic critic (§10.4): IDs, day count, duplicates."""
    issues = []
    if len(plan.days) != planner_input["trip"]["days"]:
        issues.append(f"day count {len(plan.days)} != {planner_input['trip']['days']}")
    allowed = {
        d["day"]: {c["id"] for c in d["candidates"] + d["meal_candidates"]}
        for d in planner_input["days"]
    }
    interests = set(planner_input["trip"]["interests"])
    seen: set[str] = set()
    for day in plan.days:
        for s in day.slots:
            if s.place_id not in allowed.get(day.day, set()):
                issues.append(f"day {day.day}: unknown place_id {s.place_id}")
            if s.place_id in seen:
                issues.append(f"day {day.day}: duplicate place_id {s.place_id}")
            seen.add(s.place_id)
            if s.why_tag not in interests:
                issues.append(f"day {day.day}: why_tag '{s.why_tag}' not in interests (warning)")
    return issues


# --- Ollama call ------------------------------------------------------------


def call_planner(planner_input: dict) -> dict:
    body = {
        "model": MODEL,
        "stream": False,
        "think": False,  # qwen3 thinking mode off: slower and not needed here
        "format": PlannerOutput.model_json_schema(),
        # num_ctx set explicitly: Ollama's 4096 default could silently cut a full-size prompt.
        "options": {"temperature": 0.2, "num_ctx": 8192},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(planner_input)},
        ],
    }
    req = urllib.request.Request(
        f"{BASE_URL}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return json.load(resp)


def main() -> int:
    planner_input = build_input(1)
    n_candidates = sum(len(d["candidates"]) + len(d["meal_candidates"]) for d in planner_input["days"])
    print(f"Model {MODEL} | {n_candidates} fake candidates over 3 days | {RUNS} runs | pass <= {PASS_SECONDS:.0f} s\n")

    results = []
    for run in range(1, RUNS + 1):
        planner_input = build_input(run)
        started = time.perf_counter()
        try:
            resp = call_planner(planner_input)
        except Exception as exc:  # network error or timeout: record and continue
            seconds = time.perf_counter() - started
            print(f"Run {run}: FAILED after {seconds:.1f} s: {exc}")
            results.append({"run": run, "seconds": seconds, "schema_ok": False, "issues": [str(exc)]})
            continue
        seconds = time.perf_counter() - started
        text = resp["message"]["content"]

        try:
            plan = PlannerOutput.model_validate_json(text)
            schema_ok, issues = True, content_issues(plan, planner_input)
        except ValidationError as exc:
            schema_ok, issues = False, [f"schema: {e['loc']} {e['msg']}" for e in exc.errors()]

        ns = 1e9
        stats = {
            "load_s": resp.get("load_duration", 0) / ns,
            "prompt_tokens": resp.get("prompt_eval_count", 0),
            "prompt_s": resp.get("prompt_eval_duration", 0) / ns,
            "output_tokens": resp.get("eval_count", 0),
            "output_s": resp.get("eval_duration", 0) / ns,
        }
        tps = stats["output_tokens"] / stats["output_s"] if stats["output_s"] else 0.0
        print(
            f"Run {run}: {seconds:6.1f} s | schema {'OK' if schema_ok else 'FAIL'} | "
            f"load {stats['load_s']:.1f} s, prompt {stats['prompt_tokens']} tok in {stats['prompt_s']:.1f} s, "
            f"output {stats['output_tokens']} tok in {stats['output_s']:.1f} s ({tps:.1f} tok/s)"
        )
        for issue in issues:
            print(f"        - {issue}")
        if not schema_ok:
            print(f"        raw reply (first 400 chars): {text[:400]}")
        results.append({"run": run, "seconds": seconds, "schema_ok": schema_ok, "issues": issues, **stats})

    schema_passes = sum(r["schema_ok"] for r in results)
    fast_passes = sum(r["seconds"] <= PASS_SECONDS for r in results)
    print(f"\nA-08 (schema-valid output): {schema_passes}/{RUNS} runs validated")
    print(f"A-09 (<= {PASS_SECONDS:.0f} s per call):   {fast_passes}/{RUNS} runs within the limit")
    return 0 if schema_passes == RUNS and fast_passes == RUNS else 1


if __name__ == "__main__":
    sys.exit(main())
