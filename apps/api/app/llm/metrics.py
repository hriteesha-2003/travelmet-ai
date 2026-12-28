"""A summary of LLM calls (PLAT-04, NFR-011, T-403): one job's calls, or an
evaluation run's. Both use this one definition, so a job's figures and an evaluation
report's mean the same thing.

Tokens are only what the provider reported: a call with no count adds nothing to the
sums and is counted in `calls_without_tokens`, so a sum is never passed off as
complete when it isn't.
"""

import math
from collections import Counter
from collections.abc import Iterable
from typing import Protocol

from pydantic import BaseModel, Field


class CallFigures(Protocol):
    @property
    def outcome(self) -> str: ...
    @property
    def input_tokens(self) -> int | None: ...
    @property
    def output_tokens(self) -> int | None: ...
    @property
    def latency_ms(self) -> float: ...


class LlmSummary(BaseModel):
    calls: int
    answered: int = Field(description="Calls the model answered, valid or not")
    outcomes: dict[str, int] = Field(description="Calls per outcome: ok, invalid_output, …")
    input_tokens: int = Field(description="Input tokens the provider reported, summed")
    output_tokens: int = Field(description="Output tokens the provider reported, summed")
    calls_without_tokens: int = Field(description="Calls with no token count: not in the sums")
    latency_ms: float = Field(description="Time spent in the model's calls, in all")
    latency_p50_ms: float | None = Field(description="Median call; None with no calls")
    latency_p95_ms: float | None


ANSWERED = frozenset({"ok", "invalid_output", "truncated"})


def summarise(calls: Iterable[CallFigures]) -> LlmSummary:
    listed = list(calls)
    latencies = sorted(c.latency_ms for c in listed)
    counted = [c for c in listed if c.input_tokens is not None and c.output_tokens is not None]
    return LlmSummary(
        calls=len(listed),
        answered=sum(c.outcome in ANSWERED for c in listed),
        outcomes=dict(sorted(Counter(c.outcome for c in listed).items())),
        input_tokens=sum(c.input_tokens or 0 for c in counted),
        output_tokens=sum(c.output_tokens or 0 for c in counted),
        calls_without_tokens=len(listed) - len(counted),
        latency_ms=round(sum(latencies), 1),
        latency_p50_ms=_nearest_rank(latencies, 50),
        latency_p95_ms=_nearest_rank(latencies, 95),
    )


def _nearest_rank(ordered: list[float], p: float) -> float | None:
    if not ordered:
        return None
    return round(ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)], 1)
