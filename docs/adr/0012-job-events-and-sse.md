# ADR 0012: Job events: a MongoDB log, a Redis doorbell, an SSE stream

- Status: accepted
- Date: 2026-12-22
- Related: blueprint §11.1 (`job_events`), §13.1, §13.2, §13.3; PLAN-07, PLAT-02,
  NFR-002; task T-120; ADR 0011 (jobs)

## Context

The browser follows a planning job through `GET /jobs/{id}/events` (SSE). A
connection can drop at any moment: mobile networks, proxies, an API restart. On
reconnect, `Last-Event-ID` must resume with no gap and no duplicate (T-120's check).
If SSE fails, the browser polls `GET /jobs/{id}` every 3 s. Events are written by the
API (`job.queued`, `job.failed`) and by the worker (`job.started`, `node.*`,
`job.awaiting_review`), and nodes may run in parallel. After a worker crash, `seq`
continues (§13.3).

## Decision

- **MongoDB is the log; Redis only rings the doorbell.** Every event is a
  `job_events` document. After a write, the writer publishes an empty message on
  `job-events:{job_id}`. A stream that hears it reads MongoDB for everything after the
  last seq it sent. A stream never takes an event from Redis, so pub/sub's
  at-most-once delivery can delay an event but never drop or repeat one. With Redis
  down, streams re-read MongoDB every `SSE_POLL_S` (2 s).
- **`seq` is the last one plus one, guarded by the unique index (job_id, seq).** A
  writer that loses the race waits a few ms and takes the next number. So N+1 is only
  ever written after N exists, and a reader that has seen N+1 has everything before
  it. An `$inc` counter was rejected: two writers can commit 6 before 5, and a reader
  that sends 6 has skipped 5 for good. A failed write takes no number, so there are no
  holes. The numbering lives in the log itself, so it continues after a crash.
- **Within a process, a job's writes take turns** (a lock per job in the process's
  one `EventStore`). Parallel nodes never race; only writers in two processes can,
  and by design the API writes only when no worker is running the job.
- **One subscription per API process**, a pattern subscription to `job-events:*`
  started at startup. Streams register an in-memory listener. A dedicated pub/sub
  connection per stream was rejected: uvicorn's ASGI 2.3 makes Starlette cancel a
  stream with an anyio cancel scope on disconnect, so a cleanup `await` could be
  cancelled and leak the connection. Leaving a listener needs no I/O.
- **The stream**: it sends `retry: 3000`, listens before reading (so an event written
  in between is either in the read or rings), and sends only seq > the last it sent,
  as `id: <seq>`, `event: <type>`, `data: <JobEvent JSON>`. It ends after a terminal
  event (`job.awaiting_review`, `job.succeeded`, `job.failed`, `job.cancelled`); after a
  job that ended without one, once nothing more comes; or after the job timeout plus
  2 min, when the client simply reconnects. It sends `: keepalive` every
  `SSE_KEEPALIVE_S` (15 s) of quiet and `X-Accel-Buffering: no`. While idle it asks
  every 15 s whether the job's worker is gone (`job_lost`, ADR 0011).
- **Order of writes**: `job.queued` before enqueueing, so it is always seq 1. A
  terminal event is written after the job's status and the trip's status, so a
  client that sees it finds both settled. A generate job ends with
  `job.awaiting_review` and its version id (§13.1 step 4); `job.succeeded` is for the
  review-resume job (T-130).
- **Events report; they don't decide.** The job document holds the outcome. A failed
  event write is logged (`job_event_write_failed`) and the job carries on. A stream
  that ends without a terminal event leaves the outcome to `GET /jobs/{id}`.
- **Auth as everywhere**: the bearer token, and someone else's job is a 404. The
  browser reads the stream with `fetch()`, since `EventSource` can't send the
  header. T-126 built that reader, with its reconnect and polling (ADR 0018).

## Consequences

- `GET /jobs/{id}?after=N` returns the events after N (up to 500) with the job, as
  the polling fallback.
- Every event costs a read (the last seq) and an insert, and each ring costs one read
  per open stream for that job. That is negligible at ~30 events a job.
- The planning graph (T-121) reports through `JobContext.progress`:
  `node(event, node, message, data)`, with messages from real results.
