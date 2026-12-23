# ADR 0018: The planning screen follows the job's events

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §13.1, §13.2, §13.4, §17, §S6; PLAN-01, PLAN-07; task T-126;
  ADRs 0011, 0012, 0017

## Context

T-126 builds S6, "Planning in progress". The worker already writes one event per
node, with the §S6 wording (T-121–T-125). The browser has to show them as they
happen, survive a dropped connection, and offer a retry when planning fails. The
task's check: stages appear only on events, and a failure shows a retry.

Until now nothing in the web app started a plan. Trips were saved as drafts and
stayed that way.

## Decision

### Starting and re-joining a plan

- A draft TripCard has **Plan this trip**. It calls `POST /trips/{id}/generate` and
  opens `/trips/:tripId/planning/:jobId`. It is hidden for past trips and for
  destinations whose coverage is `insufficient`, because the API would refuse both.
- If the trip is already being planned, the API answers `409 job_active` with the
  job's id (§13.4). The button then opens that job's screen instead of showing an
  error.
- **`active_job_id` on trips.** A trip being planned shows **See progress**. That
  needs its job id, and §12.2 has no endpoint for it. Calling `POST /generate` to
  get the id from the 409 was rejected: if the job had just ended, it would start a
  new plan the user didn't ask for. So `GET /trips` and `GET /trips/{id}` now return
  `active_job_id`, the trip's queued or running job. Nothing is stored on the trip.
  A list page finds its trips' jobs in one query, which the trip/status index
  serves.

### Following the job (`features/planning/follow-job.ts`)

- **The stream is read with `fetch()`.** `EventSource` can't send the bearer token
  (ADR 0012). `apiStream` in the API client shares `apiFetch`'s token refresh and
  error envelope. A small parser (`sse.ts`) follows the WHATWG rules: it handles
  split chunks, comments (the keepalive), multi-line data, `retry:` and CRLF.
- **Each event is delivered once.** Events are taken only when their seq is above
  the last one seen, whether they came from the stream or a poll.
- **When the stream ends or drops**, the job is read once with `GET
  /jobs/{id}?after=<last seq>`. That catches up on anything missed and says whether
  the job is still going. If it is, the stream reopens with `Last-Event-ID`, after
  the server's `retry` delay (3 s).
- **After two stream failures, polling takes over**, every 3 s (§13.1 step 2). The
  screen then says "Live updates are interrupted; checking every few seconds."
- **The outcome comes from the job document** (ADR 0012). After a terminal event,
  or when polling sees a finished job, the job is read and returned. A job that
  ended without a terminal event, for example a lost worker, still shows how it
  ended.
- A 404 or a 401 that survives the token refresh stops at once, as does leaving the
  page.

### What the screen shows (`features/planning/stages.ts`, pure)

- **A stage row appears only when its node's `node.started` arrives.** A
  `node.completed` for a node that never reported starting adds nothing. Every
  word on a row is the worker's own message:
  - the label is the `node.started` message;
  - the detail is the latest completed, retrying, progress or failed message.
- **A node that runs again updates its row instead of adding one.** This happens on
  a revision (Planner ⇄ validate) or a resume after a crash. The planner row reads
  "Drafting your itinerary" again, then "Draft ready (attempt 2)".
- Parallel nodes (weather and costs) run as two rows at once.
- The job's own `job.started` message ("Planning started", "Planning restarted after
  an interruption") sits under the heading.
- **Screen readers**: a polite live region carries the latest completed stage's
  message, then the outcome. That is one update per completed stage (§S6).
- **Below the stages**: one placeholder card per trip day while planning. They show
  no invented content: only "Day n" and skeleton lines.

### When it ends

- **Ready** (`job.awaiting_review`): "Your plan is ready to review" and a **Review
  your plan** link to S7 (ADR 0017). The screen does not redirect on its own, so the
  user can read the finished stages and screen readers are not moved
  mid-announcement.
- **Failed**: the failed row shows its reason. An alert repeats the §17 message
  with **Try again**, which starts a new generation job and replaces the URL with
  the new job's. The view is keyed by job id, so the new job's progress starts
  empty.
- **No retry where it can't help**: `trip_invalid` (the dates have passed) and
  `coverage_insufficient` offer **Back to your trips** instead. A refused retry,
  such as `rate_limited` ("You can plan again in N minutes"), shows the API's
  message.
- Cancel is P1 (§13.4); there is no button for it yet.

## Consequences

- The dashboard can now start plans, follow them and review them: draft, then
  planning, then in review, then approved.
- `Trip.active_job_id` is an addition to §12.2's trip read model. It is optional and
  computed, and it costs one jobs query per trip page.
- The review bar (ADR 0017) still polls its short job. It could use `followJob`
  later.
- Tests:
  - apps/web/src/features/planning/follow.test.ts (Node): the parser; streaming to
    the end; reconnecting from the last seq without duplicates; polling after two
    failures; a 404; the stage reducer, including revisions, parallel stages,
    failures and outcomes;
  - apps/web/src/features/planning/PlanningPage.test.tsx: stages appear as events
    are fed one at a time; ready links to review; a failure retries with a new job;
    no retry for `trip_invalid`; a missing job; the TripCard actions, including
    re-joining on 409;
  - apps/api/tests/unit/test_trips.py and tests/integration/test_jobs_mongodb.py:
    `active_job_id`.
