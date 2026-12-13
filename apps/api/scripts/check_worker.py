"""T-002 check: a job queued in Redis is picked up by the worker and returns a result.

local:   .venv\\Scripts\\python scripts/check_worker.py      (needs a worker running)
docker:  docker compose exec api python scripts/check_worker.py
"""

import asyncio
import sys
import time

from arq import create_pool

from app.workers.settings import redis_settings


async def main() -> int:
    pool = await create_pool(redis_settings())
    try:
        started = time.perf_counter()
        job = await pool.enqueue_job("ping", "hello from check_worker")
        if job is None:
            print("FAILED: job was not queued")
            return 1
        result = await job.result(timeout=30)
        print(f"OK in {time.perf_counter() - started:.2f} s: {result}")
        return 0
    except TimeoutError:
        print("FAILED: no worker picked up the job within 30 s")
        return 1
    finally:
        await pool.aclose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
