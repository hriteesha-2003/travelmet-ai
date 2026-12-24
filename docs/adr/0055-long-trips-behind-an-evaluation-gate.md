# ADR 0055: 8–14 day trips behind an evaluation gate

- Status: accepted; the flag is **off**: no long-trip run has been made yet
- Date: 2026-12-24
- Related: blueprint TRIP-10, D-24, §19.3, §19.4; task T-215; ADRs 0026, 0027

## Context

TRIP-10: trips up to 14 days, enabled only after the evaluation shows acceptable
quality for 8–14 day requests. T-215's check: the flag is on only if the run is
documented. A 7–8B local model's output gets harder to keep valid as a plan grows, which
is why P0 stops at 7 days (D-24).

## Decision

- **The flag.** `LONG_TRIPS_ENABLED` (default false) with `LONG_TRIPS_EVALUATION`, the
  results file of the run that justified it (`eval/results/<date>-<commit>.json`). The
  API refuses to start with the flag on and no such name.
- **The run.** eval/long-trips.yaml holds E31–E33 (8, 10 and 14 days, one per launch
  destination). It is kept apart from §19.2's dataset, which stays the blueprint's
  table. `run_eval.py --suite long` runs them like the quality suite: recorded data,
  the configured model, 3 runs each. `--suite all` never includes them.
- **"Documented"** (app/evaluation/long_trips.py): the results file exists, comes from
  a clean checkout, ran E31–E33, and docs/eval-report.md was generated from it.
  tests/unit/test_long_trips.py reads every config in the repository that sets the
  API's environment (.env.example, docker-compose.yml, CI) and fails if one turns the
  flag on without a documented run. A hosting dashboard is outside the repository: the
  release checklist must say the same there.
- **Good enough is a decision**, not a threshold in code. §19.4 step 5 sets targets only
  after a baseline, and there is no baseline yet (T-402). Whoever turns the flag on
  records why, with the report, as a new ADR.
- **Limits.**
  - Stored shapes (trip, version, draft, eval case) allow 14 days. The trip rules apply
    the server's limit: 7, or 14 with the flag. A longer trip gets the same field error
    as before (`body.days`, `less_than_equal`).
  - `GET /trips/limits` (public) says which. The trip form and the landing search use
    it, and keep 7 if it can't be read.
  - A long trip saved while the flag was on is not planned while it is off (409
    `trip_invalid`). A plan it already has can still be edited and regenerated.
  - The cheapest-plan suggestion accepts up to 14 days: it is a calculation, not a trip.

## Consequences

- Nothing changes for users until someone runs the long-trip suite with a real model,
  publishes the report and turns the flag on.
- Turning it off again keeps saved long trips readable, but they can't be planned anew.
