"""Structured output with one repair retry (PLAN-05, §10.5, §17, T-118).

`generate_validated(llm, messages, Model, context=...)` asks for JSON matching
`Model`'s schema and returns a validated `Model` instance:

1. Call the model (kind "generate").
2. Clean the answer without changing its content: strip whitespace, a markdown
   fence, a leading <think> block or a sentence around the JSON object. Then parse it
   and validate it against the Pydantic model.
3. If it fails, make one repair call (kind "repair"): the same conversation plus the
   bad answer and a list of what was wrong, by field path.
4. If the repair fails too, raise `LlmError("llm_invalid_output")`. The caller decides
   what that costs: for the Planner it uses up one of its 3 attempts (§10.5), and the
   job fails `llm_invalid_output` only when every attempt does (E25).

So one attempt makes at most 2 calls, and a generation at most 6 (§10.5). Transport
errors (timeout, unreachable) are not repaired; they pass straight through.

Each call's validity is recorded in `llm_calls` ("ok", "invalid_output", "truncated")
for the structured-output metric of §19.3. Problem lists name field paths and
Pydantic's messages, never the invalid values, so no text is echoed into logs.
"""

import json
import re
from dataclasses import dataclass, replace
from typing import Any

from pydantic import BaseModel, ValidationError

from app.llm.base import GenerateOptions, JsonSchema, LlmError, LlmResponse, Message, Usage
from app.llm.calls import CallContext, LlmClient

MAX_PROBLEMS = 8  # listed in the repair prompt; the rest are counted
MAX_ECHO_CHARS = 4000  # of the bad answer, sent back so the model can fix it

REPAIR_PROMPT = """Your last reply could not be used. Problems:
{problems}

Reply again with one JSON object that follows the schema you were given. \
Keep everything that was correct. Write only the JSON: no explanation, no markdown."""

_FENCE = re.compile(r"^```[A-Za-z]*\s*(.*?)\s*```$", re.DOTALL)
_THINK = re.compile(r"^<think>.*?</think>", re.DOTALL)


@dataclass(frozen=True)
class Structured[M: BaseModel]:
    value: M
    repaired: bool  # True when the first answer failed and the repair passed
    usage: list[Usage]  # one per call: 1, or 2 after a repair


@dataclass(frozen=True)
class Parsed[M: BaseModel]:
    value: M | None
    problems: list[str]
    truncated: bool = False

    @property
    def outcome(self) -> str:
        if self.value is not None:
            return "ok"
        return "truncated" if self.truncated else "invalid_output"


async def generate_validated[M: BaseModel](
    llm: LlmClient,
    messages: list[Message],
    model: type[M],
    *,
    context: CallContext,
    options: GenerateOptions | None = None,
    output_schema: JsonSchema | None = None,  # default: model.model_json_schema()
    validation_context: Any = None,  # passed to `model_validate`, for per-request checks
) -> Structured[M]:
    schema = output_schema or model.model_json_schema()
    check = _Check(model, validation_context)

    first, parsed = await _call(
        llm, messages, schema, options, check, replace(context, kind="generate")
    )
    if parsed.value is not None:
        return Structured(parsed.value, repaired=False, usage=[first.usage])

    repair_messages = [
        *messages,
        Message("assistant", first.content[:MAX_ECHO_CHARS]),
        Message("user", repair_prompt(parsed.problems)),
    ]
    second, reparsed = await _call(
        llm, repair_messages, schema, options, check, replace(context, kind="repair")
    )
    if reparsed.value is not None:
        return Structured(reparsed.value, repaired=True, usage=[first.usage, second.usage])

    raise LlmError(
        "llm_invalid_output",
        "The model's answer did not match the schema, even after one repair.",
        llm.provider.name,
        latency_ms=first.usage.latency_ms + second.usage.latency_ms,
        details={"problems": reparsed.problems, "first_problems": parsed.problems},
    )


@dataclass(frozen=True)
class _Check[M: BaseModel]:
    model: type[M]
    context: Any


async def _call[M: BaseModel](
    llm: LlmClient,
    messages: list[Message],
    schema: JsonSchema,
    options: GenerateOptions | None,
    check: _Check[M],
    context: CallContext,
) -> tuple[LlmResponse, Parsed[M]]:
    """One recorded call. The answer is checked once, inside the client, so the
    recorded outcome and the result returned here always agree."""
    checked: list[Parsed[M]] = []

    def outcome_of(response: LlmResponse) -> str:
        checked.append(parse_output(response, check.model, context=check.context))
        return checked[-1].outcome

    response = await llm.generate_structured(
        messages, schema, options, context=context, outcome_of=outcome_of
    )
    return response, checked[-1]


def parse_output[M: BaseModel](
    response: LlmResponse, model: type[M], *, context: Any = None
) -> Parsed[M]:
    """Validate an answer. Never raises: problems come back as a list of strings.
    `context` reaches the model's validators (Pydantic's validation context)."""
    truncated = response.finish_reason == "length"
    problems = ["The reply was cut off before it ended. Make it shorter."] if truncated else []

    text = extract_json(response.content)
    if not text:
        return Parsed(None, [*problems, "The reply was empty."], truncated)
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except ValueError as error:
        detail = (
            f"{error.msg} (line {error.lineno}, column {error.colno})"
            if isinstance(error, json.JSONDecodeError)
            else str(error)
        )
        return Parsed(None, [*problems, f"The reply is not valid JSON: {detail}."], truncated)

    try:
        value = model.model_validate(data, context=context)
    except ValidationError as error:
        return Parsed(None, [*problems, *describe(error)], truncated)
    return Parsed(value, [], truncated)


def extract_json(text: str) -> str:
    """The JSON part of an answer: no fence, <think> block or sentence around it."""
    cleaned = _THINK.sub("", text.strip()).strip()
    fenced = _FENCE.match(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    if cleaned and cleaned[0] not in "{[":
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if 0 <= start < end:
            cleaned = cleaned[start : end + 1]
    return cleaned


def describe(error: ValidationError) -> list[str]:
    """Field path and message per problem, e.g. "days.0.slots.1.place_id: Field required"."""
    details = error.errors(include_input=False, include_url=False)
    lines = [f"{_path(e['loc'])}: {e['msg']}" for e in details[:MAX_PROBLEMS]]
    if len(details) > MAX_PROBLEMS:
        lines.append(f"... and {len(details) - MAX_PROBLEMS} more problems of the same kind.")
    return lines


def repair_prompt(problems: list[str]) -> str:
    return REPAIR_PROMPT.format(problems="\n".join(f"- {p}" for p in problems))


def _path(loc: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in loc) or "(the whole reply)"


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not allowed in JSON")
