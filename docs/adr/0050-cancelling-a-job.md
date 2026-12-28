# ADR 0050: Cancelling a job

- Status: accepted
- Date: 2026-12-24
- Related: blueprint PLAN-10, §13.4, §17; task T-208; ADR 0047

## Context

PLAN-10: a user can cancel a running job, and the worker stops at the next node
boundary. §13.4: cancel sets a flag on the job; a model call under way is allowed to
finish rather than being killed. T-208's check: the job stops at the next node, with a
`job.cancelled` event.

## Decision

- `POST /jobs/{id}/cancel` answers 202 with the job.
  - **Queued** (no worker has it): it ends `cancelled` at once. The trip goes back to
    the status it had, and `job.cancelled` is written. This is an atomic update that
    matches `queued` only, so it can't race a worker claiming the job.
  - **Running:** `cancel_requested_at` is set and the job reads
    `cancel_requested: true`. The worker settles the rest.
  - **Already ended:** the job comes back unchanged (no error), so a late click is
    harmless.
  - A `resume_review` job is refused with 409 `job_not_cancellable`, because stopping
    it would half-record a decision. Another user's job is a 404. The demo is refused
    (403), unless live demo generation is on, when it may stop what it started.
- **Worker.** `GraphWorkflow.run` streams the graph (`stream_mode="updates"`). After
  each node it asks `JobContext.stop_requested()`, which reads the flag. If the flag is
  set, it raises `PlanningCancelled` before the next node starts. The job then ends
  `cancelled` with error `job_cancelled` / "Planning cancelled" (§17), and the trip goes
  back.
  - The Planner's model call is a node of its own, so it always finishes first.
  - After `save_version` the version exists, and a cancel is ignored: the plan goes to
    review as usual.
- **Web (S6).** "Stop planning" sits below the stages, then reads "Stopping after the
  current step…" until the stream ends. A cancelled job offers "Plan again" and "Back
  to the trip".

## Consequences

- A cancel arriving during a model call waits for it: up to the call's timeout (180 s
  locally).
- The thread's checkpoints stay until they expire, and the next plan uses a new thread.
- "Plan again" after a cancelled regeneration starts a full generation, not the same
  regeneration. This matches "Try again" after a failure and is noted for later.
