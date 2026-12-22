"""Sliding-window rate limits (§16.3, PLAT-06).

`check_sliding_window` is the shared scenario: it runs here against the in-memory
limiter and against real Redis in tests/integration/test_queue_redis.py.
"""

import asyncio
from datetime import UTC, datetime, timedelta

from app.core.rate_limit import MemoryRateLimiter, RateLimiter

T0 = datetime(2027, 1, 3, 10, 0, tzinfo=UTC)


async def check_sliding_window(limiter: RateLimiter, key: str) -> None:
    async def hit(seconds: float, the_key: str = key) -> tuple[bool, int, str | None]:
        d = await limiter.hit(the_key, limit=3, window_s=60, now=T0 + timedelta(seconds=seconds))
        return d.allowed, d.retry_after_s, d.token

    tokens = []
    for second in (0, 10, 20):
        allowed, wait, token = await hit(second)
        assert allowed and wait == 0 and token
        tokens.append(token)

    assert (await hit(25))[:2] == (False, 35)  # the hit at 0 leaves the window at 60
    await limiter.release(key, tokens[2])  # e.g. the request then got a 409
    assert (await hit(26))[0] is True  # the released slot is free again
    assert (await hit(30))[:2] == (False, 30)  # full again: 0, 10, 26
    assert (await hit(60.5))[0] is True  # the hit at 0 has left
    assert (await hit(61, f"{key}:other"))[0] is True  # keys are separate
    await limiter.release(key, "unknown-token")  # harmless


def test_memory_limiter_slides() -> None:
    asyncio.run(check_sliding_window(MemoryRateLimiter(), "generate:alice"))


def test_retry_after_is_at_least_one_second() -> None:
    limiter = MemoryRateLimiter()

    async def scenario() -> int:
        await limiter.hit("k", limit=1, window_s=60, now=T0)
        refused = await limiter.hit(
            "k", limit=1, window_s=60, now=T0 + timedelta(seconds=59, milliseconds=900)
        )
        return refused.retry_after_s

    assert asyncio.run(scenario()) == 1
