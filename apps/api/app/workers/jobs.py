"""Background jobs run by the arq worker.

M0 has one trivial job that proves the queue works end to end. Planning jobs
(LangGraph runs) arrive in T-119.
"""

from typing import Any


async def ping(ctx: dict[str, Any], message: str = "ping") -> dict[str, str]:
    """Echo job. `ctx` is arq's per-job context (job_id, redis connection, ...)."""
    return {"reply": message, "job_id": str(ctx.get("job_id"))}
