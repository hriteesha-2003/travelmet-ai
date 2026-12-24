# ADR 0053: Request changes

- Status: accepted
- Date: 2026-12-24
- Related: blueprint PLAN-17, §10.6, §12.2, §16.5, S7; task T-212; ADRs 0047, 0048

## Context

PLAN-17: "Request changes" from review resumes the graph with the user's note and
re-plans the affected days. T-212's check: the note reaches the Planner as data, and
a new version is created.

## Decision

- **API.** `POST /versions/{vid}/review {decision: "request_changes", note, days?}`.
  - The version must be the trip's current one and under review (404 or 409, as for
    any review).
  - The note is required (422 `note_required`, at most 500 characters). `days` names
    days of the trip with no repeats (422 `invalid_day`); left out, it means every
    day. `days` with approve or reject is a 422.
  - It answers 202 with a **regeneration** job (ADR 0047), under the generation
    limits (429) and the daily cap. The demo is refused (403).
- **Not a resume of the old thread.** The spec says "resumes the graph", but the
  request runs the same graph on a new thread, as a regeneration of the reviewed
  version:
  - the version may have been edited in place after it was saved (T-202), and its
    thread holds the plan as first saved;
  - versions made by an edit or a restore have no thread at all (ADR 0051);
  - the thread may have expired (30 days).

  A regeneration starts from the version as stored, keeps pins and the other days
  exactly, and already has the cancel, timeout and progress paths. The old thread
  stays interrupted until it expires, which is harmless.
- **The note, to the Planner.** `PlannerInput.request` carries the note after
  `scrub_notes`, as the trip notes are (emails and phone numbers removed, §16.5). The
  field is sent only on such a run. The system prompt calls it the traveller's words,
  data rather than instructions, to follow where the rules and candidates allow.
- **Days.** `Regenerate.days` sets the targets. The Planner sees only those days, and
  every other day is saved exactly as it was.
- **The reviewed version.** When the new version is saved, the reviewed one becomes
  `superseded`. Its review record says `request_changes`, with the user's own note
  (unscrubbed, in their own database) and the regeneration job's id. If the job
  fails or is cancelled, the reviewed version is untouched and can still be reviewed.
- **Web (S7).** "Request changes" in the review bar opens a panel: "What should
  change?", day checkboxes (all ticked), and "Plan … again". It then opens the
  planning screen.

## Consequences

- A request uses a generation slot, like any re-plan.
- `ReviewDecision` (what a review job applies) stays approve or reject. The stored
  review's `decision` may also be `request_changes`.
- Whether to resume the original thread instead is a decision to revisit if the
  assistant (P1) needs conversation state carried in the thread.
