# ADR 0037: Memory: explicit preferences first, learned signals later and reviewable

- Status: accepted, not built yet (P1 and P2; tasks T-105, T-106, T-309 and later)
- Date: 2026-12-24
- Related: blueprint §4, §5 (PREF-01 to PREF-05, PERS-01 to PERS-04), D-16; task T-410

## Context

A planner that remembers what you like saves typing. A planner that silently builds
a profile of you is something a user can't see, correct or reset.

## Decision

- **V1 keeps explicit preferences only** (P1): what the user enters in onboarding or
  on their profile. They pre-fill the trip form, and a trip's own choices override
  them for that trip.
- **Learned signals come later** (P2): thumbs up or down with an optional reason,
  grouped by category. A signal applies only after 2 or more consistent ratings, and
  a "What we've learned" page shows and clears them.
- **No inferred profile in V1.** Nothing is guessed from behaviour.

## Consequences

- Nothing of this is built yet. Today every trip starts from the form's defaults,
  and the Planner sees only that trip's choices.
- When preferences are built, they go through the Planner's field allowlist
  (ADR 0014) like any other input. Accessibility needs are stored as flags, never as
  free text (PREF-04).
