# ADR 0041: Onboarding, and new trips that start from saved preferences

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §14 (S3, S5), §19.1, PREF-01, PREF-03; task T-106;
  ADR 0040 (saved preferences), ADR 0031 (layout check), ADR 0022 (honest data)

## Context

T-106 adds S3, a short onboarding after sign-up. Its answers pre-fill the trip form.
Its check: skipping leaves the defaults, and new trips are pre-filled. The saved
budget band (ADR 0040) is a multiple of the cheapest plan, not an amount. Someone has
to turn it into one, and the web app adds nothing up (ADR 0022).

## Decision

- **S3 at `/onboarding`.** Sign-up goes there first, then on to `next`.
  - The redirect guard on `/register` sends a new account there too, because it
    re-renders as soon as the session starts. The session records `newAccount` for
    this.
  - Six questions, one per step, in PREF-01's order: styles, interests, budget band,
    stay, transport, pace. Each step has Back, "Skip this question" (which clears the
    answer) and Next. Focus moves to each new question's heading.
  - A review lists every answer with a Change button. Nothing is saved until "Save
    preferences", which sends the full set (`PUT` replaces everything).
  - "Skip for now", in the header, leaves without saving anything.
  - Access needs aren't asked here. They are optional and belong on the profile (S11,
    T-309).
  - The demo account sees the read-only page instead, as on every write screen.
- **S5 reads the preferences first.** It waits for them (a loading state, no retry)
  and starts from what was saved: the first saved style (a trip has one), interests,
  pace, stay and transport. A note says so. A field with no saved answer keeps the
  form's default. If the preferences can't be read, the form starts from its defaults.
- **The budget band becomes an amount only where prices exist.**
  - `GET /destinations/cheapest-plan?slug&days&travellers&stay_tier` returns the
    cheapest plan for a curated destination: stay and food with the 10% buffer,
    `app/planning/minimum_cost.py`.
  - It also returns `by_band`: each band × that amount, rounded up to a whole unit of
    the currency. Each is a `{value, source}` fact derived from the cost index.
  - The evaluation set uses the same multiples (`BAND_MULTIPLE`), so the form's
    "moderate" is the evaluation's.
  - S5 shows the saved band's amount as a suggestion with its source badge and a
    "Use ₹13,001" button. It never fills in the budget by itself.
  - With no price at that tier, it says so instead of suggesting anything. A
    destination without curated data gets no suggestion at all.
- **The layout check also fails on crushed text.** At 320 px the review's answers
  were squeezed into a column one letter wide. The page didn't scroll sideways, so the
  width check passed it. The check now also fails when a text has more lines than
  words. It found this bug, and passes after the fix.

## Consequences

- The URL hand-off from the landing search (destination, dates, travellers, budget)
  shares no fields with preferences, so neither overrides the other.
- Changing preferences later needs the profile page (S11, T-309). It reuses
  `PreferenceControl` and the question wording in `questions.ts`.
- A suggestion for a destination with no curated data would need prices we don't
  have, so there is none.
