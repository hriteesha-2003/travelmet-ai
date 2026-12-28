# ADR 0011: Generation jobs: one active per trip, lost jobs, rate limit

- Status: accepted
- Date: 2026-12-22
- Related: blueprint §11.1 (`jobs`), §13.1, §13.3, §16.3, §17; PLAN-01, PLAT-01, PLAT-06;
  task T-119; ADR 0001 (arq)

## Context

`POST /trips/{id}/generate` must return `202 {job_id}` at once, allow one active job
per trip (a second request is `409`), limit each user to 5 generations an hour, and
leave job state in MongoDB so it survives restarts (ADR 0001). The API, Redis and the
worker can each fail at any point between "job saved" and "job finished".

## Decision

- **State in MongoDB, transport in Redis.** The `jobs` document is the record
  (status, attempts, error, result). The arq job only says "run job X for user Y"
  and uses our job id as its id, so a job can't be queued twice.
- **One active job per trip is a database rule**: a unique index on `trip_id` with
  `partialFilterExpression: {status: {$in: ["queued", "running"]}}`. The service also
  checks first (to return the active job's id), but two simultaneous requests can
  only both pass that check, never both insert.
- **Order of work**: save the job `queued` → set the trip `planning` → enqueue. If
  enqueueing fails, the job is failed straight away and the trip goes back, and the
  client gets `503 service_unavailable`. A job no worker will run is never left active.
- **Lost jobs are settled when someone looks.** If the API dies between saving and
  enqueueing, or arq gives up after its retries, MongoDB says "active" while no
  worker will finish the job. Before refusing a new generation, and when a job is read,
  an active job older than 60 s whose arq status is complete or not found is failed as
  `job_lost`. Queued, deferred and in-progress count as alive, and so does a job whose
  worker crashed: arq keeps it queued and runs it again (`max_tries = 2`, §13.3). If
  Redis can't be asked, the job is assumed fine. No sweeper process is needed.
- **The worker claims a job atomically** (queued or running → running, attempts + 1)
  and only finishes an active one, so a job already ended (for example settled as lost)
  is never run or overwritten. It enforces the whole-job timeout itself
  (`JOB_TIMEOUT_S`, default 600 s, failing `job_timeout`); arq's timeout is a backstop
  60 s later.
- **Rate limit: sliding window in Redis**, one sorted set per user and action, checked
  and updated in one Lua script. "5 per hour" means at most 5 in any 60 minutes, and
  `Retry-After` is exact. Only accepted requests count: a refusal after the check
  (`409` from a race, queue down) gives the slot back.
- **Redis connects lazily in the API.** The client is created at startup without a
  connection, so the API starts and serves everything but generation while Redis is
  down; generation then answers `503`.
- **Until the planning graph exists** (T-121) the worker runs a placeholder that fails
  every job with `planner_not_ready`, rather than pretending to produce a plan.

## Consequences

- CI runs Redis as a service next to MongoDB; integration tests use their own arq
  queue name, so a dev worker never takes a test job.
- A lost job can stay "running" until someone generates again or reads it; the UI
  polls `GET /jobs/{id}` (T-120 adds events), so in practice it is settled within a
  minute of being lost.
- Events (`job.queued`, `node.*`) and the SSE stream are T-120; cancel is P1 (T-208).
