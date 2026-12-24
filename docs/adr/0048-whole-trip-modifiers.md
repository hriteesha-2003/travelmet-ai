# ADR 0048: Whole-trip modifiers

- Status: accepted
- Date: 2026-12-24
- Related: blueprint PLAN-09, §10.3, §10.4; task T-206; ADR 0047

## Context

PLAN-09 asks for the whole trip planned again for a wish: cheaper, more relaxed, or
more attractions. T-206's check is that "cheaper" lowers the typical total in the
fixtures.

## Decision

- `POST /trips/{id}/regenerate {scope: "trip", modifier}` uses ADR 0047's
  regeneration, with every day as a target and every day's pins kept. A day needs a
  `target` and takes no modifier; the trip needs a modifier and takes no target
  (otherwise 422).
- The effects are deterministic, and the model is told about them in a `change` field
  that is not sent otherwise.
  - **Cheaper.** Each day's sights are taken from the whole cluster in cost-band order:
    free, low, medium, high, then unknown. An unknown fee can't be called cheap. The
    stay tier never changes (§10.4).
  - **More relaxed / more attractions.** The pace moves one step down or up (relaxed,
    balanced, packed), with that pace's limits (§10.3). Already at the end: no change.
- Web: a "Change the whole plan" panel above the days. It explains the choice before
  anything starts.

## Consequences

- With the fake planner, "cheaper" lowers activities from ₹3,200 to ₹1,200 in the
  fixture, while "more relaxed" leaves them unchanged. The drop comes from the
  ordering, not chance.
- A real model may still pick costlier places from the list. The critic's budget swap
  (§10.4) and the budget check remain the safety net.
