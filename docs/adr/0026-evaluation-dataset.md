# ADR 0026: The evaluation dataset, its expected outcomes, and the robustness suite in CI

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.5, §8.7, §10.4, §10.5, §16.6, §17, §19; task T-401; ADRs 0013
  (planning graph), 0014 (Planner request, unknown ids), 0015 (critic and revisions)

## Context

§19.2 lists 30 evaluation cases. E01–E18 are the quality suite: the configured model
on recorded data, 3 runs each. E19–E30 are the robustness suite: a fake model and
fake adapters, deterministic, run in CI on every push. T-401 asks for the dataset
"as fixtures with expected outcomes". Its check is "Robustness cases run in CI". The
runner and the report are T-402.

§19.1 sets budgets as levels, not prices: tight, moderate, generous and impossible are
1.05×, 1.3×, 2× and 0.6× "each destination's minimum estimated cost for the chosen
tier (computed from the cost index), so no prices are invented".

## Decision

- **One file, checked on load.** `eval/cases.yaml` holds the 30 cases. Each is a trip
  as a traveller would enter it, plus `expect` (the outcome) and, for robustness
  cases, `faults` (what goes wrong). `app/evaluation/cases.py` refuses a file that
  breaks the rules. The ids must run E01–E30 in order. Robustness cases must inject a
  fault and quality cases must not. A curated destination takes a level. Only an
  Insufficient place may expect a refusal. A case that fails or is refused expects
  nothing else.
- **The minimum is the planner's.** `minimum_cost` is stay plus the priced meals,
  plus the 10% buffer. This is `minimum` in `app/planning/budget.py`, from the same
  dataset values. A meal with no price is left out, as the planner leaves it out. With
  no stay price, or no meal price at all, there is no minimum and no level. A test
  runs E13 through the graph and finds this exact minimum in the planner's critical
  budget issue. For a trip in another currency, the level is converted at the rate the
  run itself gets.
- **One check per expected outcome.** `app/evaluation/outcome.py` reads what the
  traveller would see: the saved version, its budget lines, its issues, its weather and
  route sources, and its stored rate. It also reads the job's failure code, and exactly
  what was sent to the model. The critic's auto-fixes aren't stored on the version, so
  the run gathers them from each validate pass. Each check returns what went wrong, in
  words, so a failure says why.
- **The robustness suite runs the real graph.** `tests/eval/robustness.py` builds each
  case's world:
  - The places come through the real Overpass adapter from a mocked endpoint, so
    E19's cache and E20's failure are the adapter's own.
  - Weather, rates and routing are the planning fakes, set to fail as their adapters
    do.
  - The model is the fake Planner, whose first answer a fault edits or replaces.
  - Curated data is the real dataset.
  - The places are made up, in Overpass's JSON shape. Only the ticketed sights take
    their OpenStreetMap ids from the dataset's fee list, so the curated fees apply to
    them. They sit at the edge of the layout, so a plan near the centre needn't pay for
    them.
- **A case can't pass without its fault.** Each run reports which of its faults really
  happened. Overpass must have been down while the cache served, the model's answer
  must have been edited, and so on. Each case also has a control: the same trip with
  nothing wrong. The control must plan cleanly, and must not show what the case expects
  of its fault (a failure, a repair, a fix, straight-line legs, missing weather, a
  missing conversion).
- **Its own CI step.** CI runs `pytest tests/eval -v` as "Evaluation robustness suite,
  E19–E30", and the main step skips that folder, so the suite shows by name and runs
  once. It takes about 4 seconds.

### Where the file departs from §19.2

A test compares every case with its row in the blueprint's table. It allows only these
differences:

- **E16–E18 give an amount, not "Moderate".** A Map-only or Insufficient place has no
  cost index, so no level can be computed, and no budget check runs on its plan. The
  amounts are what a traveller might type. They are not prices, and no result rests on
  them.
- **E11's "Budget travel" is the budget style, with food as the interest.** "Budget"
  is a trip style, not one of the interests.
- **E18's place** is a point in a sparsely mapped part of Uttarakhand, the one
  `test_coverage.py` already uses. It has no name to give.
- **E26 expects a repair, not needs_review.** An answer that names a place it wasn't
  offered is invalid output (ADR 0014), so it is repaired at once. If every attempt
  names one, the job fails `llm_invalid_output` (ADR 0015, E25's path). It doesn't
  save a needs_review version.
- **E28's zig-zag crosses days' clusters.** Within one day's cluster the stops are too
  close for any order to trip the travel check. The model may choose any offered
  place, so the fault takes the two short sights farthest apart, on any day. Legs
  between clusters use the labelled straight-line estimate.

E16–E18's tiers are expectations, as §19.2 says. The coverage audit decides them at run
time (T-402), and a case is replaced if its place lands in another tier.

## Consequences

- The robustness numbers measure recovery, not plan quality: the fake Planner always
  answers well unless a fault says otherwise. Quality numbers come only from T-402's
  runs with the real model.
- A few quality cases also run against the fakes, in `test_eval_dataset.py`, to test
  the checks themselves. They measure nothing about plans.
- Some quality checks can't run on the fakes and wait for T-402: E08 needs historical
  weather and E05 needs the model to choose a ticketed sight.
- Changing the critic, the budget formulas or the scrubber can break a robustness case.
  That is the point. If the change is intended, the case's expectation changes with it,
  in the same commit, and the reason goes in the commit message.
