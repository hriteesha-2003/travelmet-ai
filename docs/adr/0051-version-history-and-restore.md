# ADR 0051: Version history and restore

- Status: accepted
- Date: 2026-12-24
- Related: blueprint ITIN-06, AC-19, §11.3, S12; task T-209; ADRs 0043, 0047

## Context

ITIN-06 asks for a version history screen with restore. S12 is a timeline of versions,
each with what changed and a Restore button. T-209's check: a restore returns exactly
the earlier state, as a new version.

## Decision

- **Restore.** `POST /versions/{vid}/restore` (201, the new version) uses ADR 0043's
  `apply_change("restore")`.
  - It copies the earlier version's `days`, `budget`, `issues` and `fx` exactly.
    Nothing is planned, priced or checked again: "exactly the earlier state" means the
    numbers too.
  - The new version is `proposed` (or `needs_review` with a critical issue), with
    `derived_from` set and no review. The trip points at it and goes to review. The
    approved version stays approved until the new one is approved.
  - Refusals: 409 `version_is_current`, 409 `job_running`, 404, 403 for the demo.
- **What changed** is computed in code (`app/modules/itinerary/history.py`).
  - Each version is compared with the one it came from: `derived_from`, or else the
    version numbered just before it.
  - It reports the days whose stops, order or start times differ, the stops added and
    removed (by place; a move between days is neither), and the change in the typical
    total when both totals are in the same currency.
  - The list reads only the fields this needs (`SUMMARY_FIELDS` projection), never
    the whole plans.
- **Reviewing a derived version.** Versions made by an edit or a restore have no
  generation thread, and before this they could not be reviewed (409). Their review
  job now runs on a fresh, empty thread. The worker's existing expired-thread path
  (§10.6) then applies the decision directly, with the same rules.
- **Web S12** (`/trips/:id/versions`, linked from the trip header).
  - The versions are listed newest first, each with its status, its origin ("Restored
    from version 1"), the date, the stops, the typical total, and what changed in words.
  - "Restore version N" explains what will happen and asks first, then opens the
    review of the new version. The demo and a trip being planned get no restore.

## Consequences

- The candidate pool (ADR 0046) belongs to the latest generation. After a restore,
  "Replace" on a stop that is no longer in it answers 409 `no_candidates_kept`.
- A restored plan's prices are the old ones. The review shows its date, and the
  "out of date" flag (T-210) is the place to say so if the trip changed meanwhile.
- The review record of a derived version says `thread_expired: true`. That is
  accurate (there is no thread), but it doesn't distinguish "never had one".
