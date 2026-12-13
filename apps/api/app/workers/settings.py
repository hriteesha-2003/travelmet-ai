"""arq worker configuration (blueprint §9: worker runs every LangGraph workflow).

Start a worker:   arq app.workers.settings.WorkerSettings
Health check:     arq --check app.workers.settings.WorkerSettings
"""

from typing import Any, ClassVar

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.workers.jobs import ping


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(get_settings().log_level)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping]
    on_startup = startup
    redis_settings = redis_settings()
    # Retries are bounded everywhere (blueprint §17); per-job limits come with T-119.
    max_tries = 2
    health_check_interval = 10
