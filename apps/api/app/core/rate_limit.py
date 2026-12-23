"""Rate limits with counters in Redis (§16.3, PLAT-06).

A sliding window: each accepted request is stored with its time in a sorted set
`rl:{key}`; requests older than the window drop out. So "5 per hour" means at most 5
in any 60 minutes, and `Retry-After` is exact: when the oldest of them leaves the window.

`hit()` returns a token; `release(token)` gives the slot back, for a request that was
counted but then refused for another reason (a job already running, the queue down),
so the user is never charged for work that didn't start.

The check and the add run as one Lua script, so two requests cannot both take the last
slot. If Redis is unreachable, the limiter raises `DependencyDown`; each caller decides
what that means (generation refuses with 503; autocomplete goes on unlimited, ADR 0029).

Every limit answers with `rate_limited(...)`: 429 `rate_limited`, `Retry-After` in
whole seconds and the same number in `details.retry_after_s` (§12.3, §16.3).
"""

import math
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Protocol

from fastapi import Depends, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import AppError, DependencyDown

PREFIX = "rl:"

# KEYS[1]: the set. ARGV: now (ms), window (ms), limit, member.
# Returns {1, 0} when allowed (and recorded), {0, wait_ms} when refused.
_SLIDING_WINDOW = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window - now}
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after_s: int = 0  # whole seconds until a slot frees; 0 when allowed
    token: str | None = None  # pass to release() to give the slot back


class RateLimiter(Protocol):
    async def hit(self, key: str, *, limit: int, window_s: int, now: datetime) -> Decision: ...

    async def release(self, key: str, token: str) -> None: ...


def rate_limited(retry_after_s: int, message: str) -> AppError:
    """The 429 every limit answers with; `message` says when the user can try again."""
    return AppError(
        429,
        "rate_limited",
        message,
        details={"retry_after_s": retry_after_s},
        headers={"Retry-After": str(retry_after_s)},
    )


def _wait_s(wait_ms: float) -> int:
    return max(1, math.ceil(wait_ms / 1000))


class RedisRateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(self, key: str, *, limit: int, window_s: int, now: datetime) -> Decision:
        token = uuid.uuid4().hex
        now_ms = int(now.timestamp() * 1000)
        try:
            # redis-py types eval for its sync and async clients at once, hence the ignore.
            allowed, wait_ms = await self._redis.eval(  # type: ignore[misc]
                _SLIDING_WINDOW,
                1,
                PREFIX + key,
                str(now_ms),
                str(window_s * 1000),
                str(limit),
                token,
            )
        except RedisError as error:
            raise DependencyDown("rate limit store unreachable") from error
        if allowed:
            return Decision(True, token=token)
        return Decision(False, retry_after_s=_wait_s(wait_ms))

    async def release(self, key: str, token: str) -> None:
        try:
            await self._redis.zrem(PREFIX + key, token)
        except RedisError:
            pass  # the slot expires with the window anyway


class MemoryRateLimiter:
    """The same rules in a dict: for unit tests and single-process scripts."""

    def __init__(self) -> None:
        self.hits: dict[str, list[tuple[float, str]]] = {}

    async def hit(self, key: str, *, limit: int, window_s: int, now: datetime) -> Decision:
        now_ms = now.timestamp() * 1000
        window_ms = window_s * 1000
        live = [(t, m) for t, m in self.hits.get(key, []) if t > now_ms - window_ms]
        self.hits[key] = live
        if len(live) >= limit:
            oldest = min(t for t, _ in live)
            return Decision(False, retry_after_s=_wait_s(oldest + window_ms - now_ms))
        token = uuid.uuid4().hex
        live.append((now_ms, token))
        return Decision(True, token=token)

    async def release(self, key: str, token: str) -> None:
        self.hits[key] = [(t, m) for t, m in self.hits.get(key, []) if m != token]


def get_rate_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = RedisRateLimiter(request.app.state.redis)
    return limiter


RateLimiterDep = Annotated[RateLimiter, Depends(get_rate_limiter)]
