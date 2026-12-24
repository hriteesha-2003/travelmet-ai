# ADR 0043: How changes to a plan become versions

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §11.2, §11.3, ITIN-04 to ITIN-06; task T-201; ADR 0016, ADR 0017

## Context

Generations already make a version each (T-125). M3 adds edits (T-202 to T-206), a
restore (T-209) and the assistant's proposals (T-305). §11.3 says which of these make
a new version. T-201 puts those rules in one place, before any of those features use
them.

## Decision

- `app/modules/itinerary/changes.py` has `apply_change(kind, content)`. Every change
  goes through it. `content` builds the new days, budget and issues from the version
  the change starts from. It is code, never the LLM.
- **In place:** an edit to a version still under review (`proposed`,
  `needs_review`). Its status is worked out again from its issues.
  - Each edit in place adds 1 to the version's `revision`. An edit made on an older
    revision is refused with 409 `version_changed`, so one tab never silently
    overwrites another.
- **New version:** the first edit of an approved or rejected version, every restore,
  and every applied assistant proposal.
  - A new version starts `proposed` (or `needs_review` with a critical issue), with no
    review.
  - `created_from` says how it was made, and `derived_from` names the version it came
    from. It has no `generation`, because one version per job is a unique index.
  - The trip points at the new version and goes back to `in_review`. The approved
    version stays approved until the new one is approved, and only then is it
    superseded (ADR 0017).
- **Which version:** edits and assistant changes apply only to the trip's current
  version (409 `version_not_current`). A restore copies an older one (409
  `version_is_current` for the current one).
- **No changes while planning:** 409 `job_running`. The demo can't change anything:
  403.

## Consequences

- T-202 to T-206 only write `content` functions. The storage rules are tested once,
  in `tests/unit/test_versioning.py`.
- Restore (T-209) is `apply_change("restore", lambda v: {})`, so it is an exact copy
  as a new version.
