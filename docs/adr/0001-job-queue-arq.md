# ADR 0001: Use arq for the background job queue

- Status: accepted
- Date: 2026-12-12
- Related: blueprint §9 (worker layer), §13 (jobs), §28 assumption A-10, task T-002

## Context

The API must never wait on an LLM or slow external call (§9). Planning runs in a worker
fed by a Redis-backed queue. The blueprint names arq. Assumption A-10 asked whether arq
is maintained and compatible with current Python and Redis.

Findings (checked 2026-12-12 on PyPI and the GitHub repository):

- Latest release 0.28.0 (2026-04-16); previous 0.27.0 (2026-02-02). MIT licence.
- Supports Python 3.9 to 3.14; we use 3.13 in Docker and 3.14 locally.
- README and PyPI: arq is "in maintenance only mode" (upstream issue #510). Fixes and
  releases continue; new features are unlikely.
- Depends on `redis[hiredis]>=4.2.0,<6`, so we run redis-py 5.x rather than the newest client.
- Verified locally: arq 0.28.0 with redis-py 5.3.1 against a Redis 8.12 server queues,
  runs and returns a job (`scripts/check_worker.py`).

## Decision

Use arq 0.28.x, pinned to `>=0.28,<0.29`.

We need only its stable core: enqueue, bounded retries, job results, a health check and
asyncio-native workers. Its maintenance-only status is acceptable for that.

## Consequences

- Keep all arq usage inside `app/workers/` and job-enqueue helpers, so replacing it later
  touches one area. Job state the product depends on (status, attempts, events) lives in
  MongoDB (PLAT-01), not only in arq's Redis keys.
- We cannot upgrade redis-py past 5.x while on arq. Revisit if that blocks a needed fix.
- Revisit this decision if arq stops releasing security fixes, breaks on a new Python
  version, or M1 needs features it lacks. Candidates to evaluate then: SAQ, Taskiq, Dramatiq.
