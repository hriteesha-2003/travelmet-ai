"""T-118 check: a malformed answer is repaired, or fails with `llm_invalid_output` (PLAN-05).

Fixtures in tests/fixtures/llm/ are hand-written Planner answers in the §10.3 output
shape, each broken the way small local models break JSON. `Draft` mirrors that shape;
the Planner's own models arrive with T-123.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.llm.base import LlmError, Message
from app.llm.calls import CallContext, LlmClient, MemoryCallLog
from app.llm.fake import FakeProvider, FakeReply
from app.llm.structured import (
    MAX_ECHO_CHARS,
    MAX_PROBLEMS,
    extract_json,
    generate_validated,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "llm"
MESSAGES = [Message("system", "Plan the trip as JSON."), Message("user", "Day 1 candidates: ...")]
CONTEXT = CallContext(node="planner", job_id="job_1", attempt=2)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftSlot(_Strict):
    slot: Literal["morning", "afternoon", "evening"]
    place_id: str = Field(pattern=r"^osm:(node|way|relation)/\d+$")
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    why_tag: str
    why: str = Field(max_length=160)


class DraftDay(_Strict):
    day: int = Field(ge=1, le=7)
    title: str = Field(max_length=60)
    slots: list[DraftSlot] = Field(min_length=1, max_length=6)


class Draft(_Strict):
    days: list[DraftDay] = Field(min_length=1, max_length=7)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


VALID = fixture("valid.json")


def setup(*replies: str | FakeReply | LlmError) -> tuple[FakeProvider, MemoryCallLog, LlmClient]:
    fake = FakeProvider(list(replies))
    log = MemoryCallLog()
    return fake, log, LlmClient(fake, log)


def generate(llm: LlmClient, **kwargs: Any) -> Any:
    return asyncio.run(generate_validated(llm, MESSAGES, Draft, context=CONTEXT, **kwargs))


def outcomes(log: MemoryCallLog) -> list[tuple[str, str, int]]:
    return [(c.kind, c.outcome, c.attempt) for c in log.calls]


# --- Valid on the first call -------------------------------------------------------------


def test_valid_answer_needs_one_call() -> None:
    fake, log, llm = setup(VALID)
    result = generate(llm)
    assert isinstance(result.value, Draft)
    assert result.value.days[0].slots[1].place_id == "osm:node/1002"
    assert result.repaired is False and len(result.usage) == 1
    assert len(fake.requests) == 1
    assert outcomes(log) == [("generate", "ok", 2)]


@pytest.mark.parametrize("name", ["fenced.md", "think_preamble.txt"])
def test_cleanup_without_a_repair_call(name: str) -> None:
    """A fence, a <think> block or a sentence around valid JSON costs no extra call."""
    fake, log, llm = setup(fixture(name))
    result = generate(llm)
    assert result.value.days[0].slots[0].place_id == "osm:way/1001"
    assert len(fake.requests) == 1 and outcomes(log) == [("generate", "ok", 2)]


def test_the_schema_sent_is_the_models_own() -> None:
    fake, _, llm = setup(VALID)
    generate(llm)
    assert fake.requests[0].output_schema == Draft.model_json_schema()


def test_a_custom_schema_can_be_sent() -> None:
    fake, _, llm = setup(VALID)
    generate(llm, output_schema={"type": "object", "title": "Ollama-friendly"})
    assert fake.requests[0].output_schema["title"] == "Ollama-friendly"


# --- Malformed, then repaired ------------------------------------------------------------

MALFORMED = {
    "trailing_comma.txt": ("invalid_output", "not valid JSON"),
    "missing_field.json": ("invalid_output", "days.0.slots.1.place_id: Field required"),
    "wrong_types.json": ("invalid_output", "days.0.day: Input should be a valid integer"),
    "truncated.txt": ("truncated", "cut off"),
    "no_json.txt": ("invalid_output", "not valid JSON"),
}


def reply(name: str) -> FakeReply:
    return FakeReply(fixture(name), "length" if name == "truncated.txt" else "stop")


@pytest.mark.parametrize("name", MALFORMED)
def test_malformed_fixture_is_repaired(name: str) -> None:
    first_outcome, problem = MALFORMED[name]
    fake, log, llm = setup(reply(name), VALID)
    result = generate(llm)

    assert isinstance(result.value, Draft)
    assert result.repaired is True and len(result.usage) == 2
    assert outcomes(log) == [("generate", first_outcome, 2), ("repair", "ok", 2)]

    repair = fake.requests[1].messages
    assert repair[: len(MESSAGES)] == MESSAGES  # the same conversation...
    assert repair[-2] == Message("assistant", fixture(name))  # ...its bad answer...
    assert repair[-1].role == "user" and problem in repair[-1].content  # ...and what was wrong
    assert fake.requests[1].output_schema == fake.requests[0].output_schema


def test_every_schema_problem_is_named() -> None:
    fake, _, llm = setup(fixture("wrong_types.json"), VALID)
    generate(llm)
    prompt = fake.requests[1].messages[-1].content
    for expected in (
        "days.0.day: Input should be a valid integer",
        "days.0.slots.0.slot: Input should be 'morning', 'afternoon' or 'evening'",
        "days.0.slots.0.place_id: String should match pattern",
        "days.0.slots.0.start: String should match pattern",
        "days.0.slots.0.price_inr: Extra inputs are not permitted",
    ):
        assert expected in prompt


def test_problems_never_quote_the_bad_values() -> None:
    fake, _, llm = setup(fixture("wrong_types.json"), VALID)
    generate(llm)
    problems = fake.requests[1].messages[-1].content
    assert "9:30am" not in problems and "Amber Fort" not in problems


# --- Malformed twice: llm_invalid_output -------------------------------------------------


@pytest.mark.parametrize("name", MALFORMED)
def test_malformed_twice_fails_with_llm_invalid_output(name: str) -> None:
    fake, log, llm = setup(reply(name), fixture("missing_field.json"))
    with pytest.raises(LlmError) as raised:
        generate(llm)
    error = raised.value
    assert error.code == "llm_invalid_output"
    assert error.provider == "fake"
    assert error.details["problems"] == ["days.0.slots.1.place_id: Field required"]
    assert error.details["first_problems"]
    assert len(fake.requests) == 2  # exactly one repair, never more (§10.5)
    assert [c.kind for c in log.calls] == ["generate", "repair"]
    assert log.calls[1].outcome == "invalid_output"


# --- Transport errors are not repaired ---------------------------------------------------


def test_transport_error_passes_straight_through() -> None:
    fake, log, llm = setup(LlmError("llm_timeout", "slow", "fake", 300_000.0))
    with pytest.raises(LlmError, match="llm_timeout"):
        generate(llm)
    assert len(fake.requests) == 1 and outcomes(log) == [("generate", "llm_timeout", 2)]


def test_transport_error_during_repair_passes_through() -> None:
    fake, log, llm = setup(
        fixture("trailing_comma.txt"), LlmError("llm_unavailable", "down", "fake")
    )
    with pytest.raises(LlmError, match="llm_unavailable"):
        generate(llm)
    assert outcomes(log) == [("generate", "invalid_output", 2), ("repair", "llm_unavailable", 2)]


# --- Limits ------------------------------------------------------------------------------


def test_a_huge_bad_answer_is_echoed_only_in_part() -> None:
    huge = '{"days": "' + "x" * 50_000 + '"}'
    fake, _, llm = setup(huge, VALID)
    generate(llm)
    assert len(fake.requests[1].messages[-2].content) == MAX_ECHO_CHARS


def test_long_problem_lists_are_capped() -> None:
    many_bad_days = {"days": [{"day": 99, "title": "x", "slots": []} for _ in range(7)]}
    fake, _, llm = setup(json.dumps(many_bad_days), VALID)
    generate(llm)
    lines = [
        line for line in fake.requests[1].messages[-1].content.splitlines() if line[:2] == "- "
    ]
    assert len(lines) == MAX_PROBLEMS + 1
    assert "more problems" in lines[-1]


def test_nan_and_infinity_are_rejected() -> None:
    fake, _, llm = setup('{"days": NaN}', VALID)
    generate(llm)
    assert "NaN is not allowed" in fake.requests[1].messages[-1].content


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('  {"a": 1}  ', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ("```\n[1, 2]\n```", "[1, 2]"),
        ('<think>{"no": 1}</think>\n{"a": 1}', '{"a": 1}'),
        ('Sure! {"a": {"b": 2}} Hope that helps.', '{"a": {"b": 2}}'),
        ("no json here", "no json here"),
        ("", ""),
    ],
)
def test_extract_json(text: str, expected: str) -> None:
    assert extract_json(text) == expected
