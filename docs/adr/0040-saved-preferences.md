# ADR 0040: Saved preferences

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §11.1 (`user_preferences`), §12.2, D-16, PREF-01 to PREF-04;
  task T-105; ADR 0037 (memory), ADR 0005 (trip choices)

## Context

T-105 stores what a user tells us about how they travel, so onboarding (T-106) can
ask once and new trips can start from it. Its check is a round trip. D-16 allows only
explicit preferences in V1, nothing inferred.

## Decision

- **One document per user** in `user_preferences`, with a unique index on `user_id`.
  `GET` and `PUT /users/me/preferences` are about the caller only, so no id appears
  in the path.
- **The trip form's own choices.** `styles`, `interests`, `stay_tier`, `transport`
  and `pace` use the Literals in `app/modules/trips/options.py`, so a saved choice is
  always valid on the form. Every field is optional: a skipped question stays empty.
- **Budget band** is `tight`, `moderate` or `generous`, as in the evaluation set
  (§19.1): 1.05×, 1.3× or 2× the cheapest plan at the chosen stay tier. It's a
  relation, not an amount, because currencies and trip lengths differ.
- **Accessibility needs** are flags (`step_free`, `limited_walking`), never free text
  (PREF-04).
- **`PUT` replaces everything.** The form always sends every field, and replacing
  means a cleared choice really clears. `saved_at` says when they were saved, or
  null if never.
- **The demo can't save**: 403 `demo_read_only`, like every write.

## Consequences

- T-106 reads them to pre-fill the trip form. The band suggests an amount only where
  a cheapest plan can be worked out, which means curated destinations.
- The flags are stored but not yet sent to the Planner. Using them as constraints
  needs a request field and evaluation cases.
- Deleting an account (T-309) must delete this document too.
