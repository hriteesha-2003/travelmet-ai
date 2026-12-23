# ADR 0017: Human review as a graph interrupt, resumed by a review job

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §10.6, §11.2, §12.2, §13.1, §S7, D-04; PLAN-13, ITIN-02,
  ITIN-03; task T-130; ADRs 0011, 0012, 0013, 0016

## Context

T-130 makes human review a real step of the planning graph (D-04). After
`save_version`, the run waits for the user. Approving or rejecting starts a job that
resumes the same run with the decision. The task's check: approve and reject both
resume correctly, and approving a `needs_review` version needs an acknowledgement.

## Decision

### The graph

```
… → save_version → human_review (interrupt) → apply_decision → END
```

- **`human_review`** calls LangGraph's `interrupt()` with the version id and status.
  The step is checkpointed and the generation job ends. As before, the generation
  job writes `job.awaiting_review` and ends `succeeded` (§13.1 step 4). On resume,
  the node checks the decision is for this run's version and returns it as
  `review`. The node writes no events: LangGraph runs it again from the top on
  resume, so an event written before `interrupt()` would appear twice.
- **`apply_decision`** (`app/planning/review.py`) records the decision:
  - **Approve**: the version becomes `approved` and every other approved version of
    the trip becomes `superseded`. The trip becomes `approved` with
    `approved_version_id` set to this version (§11.2).
  - **Reject**: the version becomes `rejected`. The trip goes back to `approved` if
    an earlier approved version still stands, otherwise to `draft` so it can be
    planned again. §11.2 does not say what a rejection does to the trip; this keeps
    `approved_version_id` true and leaves no trip stuck `in_review`.
  - Its stage reads "Recording your decision", then "Plan approved" or "Plan
    rejected".
  - Its data holds the version id, the decision and both new statuses.
- The version stores the decision as `review`:
  - decision, note, `acknowledged_issues`, `decided_at`;
  - the review job's id;
  - `thread_expired`.
  The schema requires an approved, rejected or superseded version to have a
  matching `review`. It also refuses an approval of a version with critical issues
  that was not acknowledged.

### The API (`app/modules/itinerary/`)

- **`POST /versions/{vid}/review`** (`decision`, optional `note` up to 500
  characters, `acknowledge_issues`) answers `202 {job_id}`. Its checks run in this
  order:
  1. 404 `version_not_found`: not the caller's version, or a malformed id.
  2. 409 `version_not_reviewable`: the version is not `proposed` or
     `needs_review`, or no generation made it.
  3. 409 `version_not_current`: a newer version exists for the trip.
  4. 422 `decision_not_available`: `request_changes`. The spec lists it, but it is
     P1, so the field accepts it and refuses it with its own code.
  5. 422 `acknowledgement_required`: approving `needs_review` without
     `acknowledge_issues: true` (ITIN-03).
  6. 409 `job_active`: the trip already has an active job. Review jobs share the
     generation's one-active-job-per-trip index (ADR 0011).
- The job is a `resume_review` job. Its `thread_id` is the generation job's id,
  because the generation used its own id as the thread (ADR 0013). The job stores
  the decision, which the worker reads; the request does not carry it to the worker.
  The event is `job.queued` "Queued: approving your plan" or "Queued: rejecting
  your plan".
- **Reads**: `GET /versions/{vid}` and `GET /trips/{id}/versions` (§12.2). The list
  is a summary, newest first: number, status, issue counts and dates, without the
  days. ADR 0016 left these to T-127. They come now because the review bar needs
  them.
- **Contract**: two models were both named `Budget`, the trip's and the version's.
  Once version reads were in the OpenAPI spec, FastAPI gave each a module-path name
  (`AppModulesTripsSchemasBudget`). The version's model is now `ItineraryBudget`,
  so the trip's `Budget` that the web app already uses keeps its name.

### The worker (`app/workers/generation.py`)

- arq's `resume_review` function shares the generation's job lifecycle: start, an
  attempt with the same timeout and error mapping, and finish. It calls
  `GraphWorkflow.resume` and ends `succeeded` with `{version_id, decision}`. Its
  `job.succeeded` event message is "Plan approved" or "Plan rejected".
- A failed review job leaves the version under review and the trip `in_review`,
  so the user can decide again.

### Resuming (`GraphWorkflow.resume`)

| Thread state | What happens |
| --- | --- |
| Waiting at `human_review` | Resume with `Command(resume=decision)` |
| Finished | Nothing runs; the decision already applied is returned |
| Cut off after `save_version`, before the interrupt | Run on to the interrupt, then resume |
| Cut off in `apply_decision` | Replace the stored decision with this job's, then run on |
| No checkpoints (expired after 30 days) | Apply the decision directly, `thread_expired: true` |

- **Repeats are harmless.** The repository's `decide` is one atomic update. It
  matches only a version still under review, or one this same job already decided.
  So a retried job gets the same answer and never overwrites another job's
  decision. `needs_review` is matched only when the review carries the
  acknowledgement.
- **A stale decision is replaced.** Suppose a review job fails while applying, for
  example when the worker re-checks the acknowledgement and refuses. The thread then
  holds that job's decision. The user's next decision is a new job, and
  `aupdate_state(..., as_node="human_review")` puts its decision in place before
  the graph runs on.
- **Expired threads are handled by the worker, not the API.** §10.6 says the API
  updates the version directly. Doing it in the worker gives the UI one path,
  submit and then follow the job, whether or not the thread has expired. It also
  keeps every status change in `apply_review`.

### The acknowledgement is checked three times

1. In the API (422 `acknowledgement_required`), which tells the user what to do.
2. In the repository's atomic update, so that a request racing a status change
   cannot approve without it.
3. In the schema validator, so that no approved version is stored without it.

### The review bar (S7, `apps/web/src/features/review/`)

- `/trips/:tripId/review` shows the trip's current version: each day's stops and
  the sticky review bar with Approve and Reject. A TripCard in review links to it.
  The full workspace (S8) is T-127, and issue callouts are T-133. This page lists
  the days only so the user can see what they are approving.
- For `needs_review`, an issue panel lists each problem, critical first. Approve
  stays disabled until "I understand these issues" is ticked; Reject needs no
  acknowledgement.
- After submitting, the bar polls `GET /jobs/{id}` every second (T-120's polling
  fallback). It shows the outcome from the job's `job.succeeded` message, or the
  job's error. When the job ends, the bar reads the trip and the version again.
  One short job does not need a stream. T-126's planning screen uses SSE.

## Consequences

- Each run now leaves 11 checkpoint documents: 9 at the interrupt, plus 2 more after
  the decision is applied.
- A generation thread that is never reviewed stays interrupted until its
  checkpoints expire. That costs nothing, and a newer generation makes its version
  `version_not_current`.
- ADR 0016's timeout window remains. A version saved just before the whole-job
  timeout leaves the trip `draft` with `current_version_id` set. The review
  endpoint does not check the trip's status, so that version can still be approved
  if the user opens its page. No UI path leads there, and the next generation
  replaces it as current.
- Tests:
  - tests/unit/test_planning_review.py (real graph, in-memory saver): the pause;
    approve and reject; supersede, and a rejection that keeps the earlier approval;
    the acknowledgement refused, then given; a repeated job; a crash while applying;
    expiry; another version's id;
  - tests/unit/test_review_worker.py: the job's events, result and failures;
  - tests/unit/test_review_api.py: every rule above, and the reads;
  - tests/integration/test_versions_mongodb.py: `decide` once, the acknowledgement,
    supersede and the list against MongoDB;
  - apps/web/src/features/review/review.test.tsx: approve and reject end to end on
    the page, the acknowledgement gate, refusals, a failed job, the TripCard link.
- Still to come: Request changes and Regenerate day (P1).
