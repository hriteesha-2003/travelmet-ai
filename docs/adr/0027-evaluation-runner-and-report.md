# ADR 0027: The evaluation runner, recorded API answers, and the report

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §16.8, §19.1, §19.3, §19.4; task T-402; ADR 0026 (the dataset)

## Context

T-402 asks for the evaluation runner and the report generator. Its check is
"`docs/eval-report.md` generated from a real run". §19.4 sets the process:

1. Record API fixtures once per launch destination, and commit them with their
   retrieval date.
2. Fix the configuration: model and quantisation, temperature, seed, prompt version,
   hardware.
3. Run the quality suite 3 times a case and the robustness suite once. Raw results go
   to `eval/results/<date>-<commit>.json`.
4. Generate the report from the results: the configuration, a table per metric,
   failures with links to traces, and a comparison with the previous run.

§19.3 defines the metrics. Some of them need what only the planning graph's state
holds:
- the researched places, for relevance and hallucinated ids;
- the Planner's first draft before the critic, for revision success;
- the day tables, for route length against the shortest ordering.

## Decision

- **Runs happen in process, without a database.** `app/evaluation/runner.py` builds
  the trip from the case and runs the real planning graph up to the review step. It
  uses in-memory trips and versions, and the curated datasets from `data/destinations`
  (`app/evaluation/memory.py`). It then reads the graph's checkpoints for the metrics.
  The API would hide that state, so runs don't go through it.
- **Answers are recorded, then replayed** (`app/evaluation/fixtures.py`).
  - `run_eval.py --record` asks the live services through the real adapters with no
    cache. It keeps every answer in `eval/fixtures/<destination>.json`, with the time
    it was recorded.
  - Every run, recording or replaying, plans with its clock at that time. So the trips
    get the same dates and ask the same questions.
  - In replay, a question the recording lacks is an error that says what to record. A
    route is the exception: a day's final order is the model's choice, so its route
    can be new. With `--live-routes` it is asked from OSRM and kept. Without it, the
    labelled straight-line estimate is used (`route_not_recorded`).
  - Live calls are counted per provider for "external API success rate". A replayed
    run says that metric wasn't measured.
- **The configuration is fixed and stated.**
  - The model's seed is fixed at 42. The runner's provider wrapper sets it, so the
    product's Planner options don't change.
  - The prompt version is a hash of the system prompt, the repair prompt and the call
    options. Any change to them makes a new version.
  - Ollama reports the model's quantisation. Other providers report nothing, and the
    report says "not reported".
  - CPU, cores and memory are read from the machine. The GPU is whatever `--gpu`
    says, or "not stated".
  - The model is named only when the quality suite ran. The robustness suite never
    calls it.
- **Metrics are pure functions of a results file** (`app/evaluation/metrics.py`), so
  a report can be made again from old results.
  - A metric with nothing to measure is None and prints "not measured". It never
    prints 0.
  - Percentiles are nearest-rank.
  - Data-source coverage has no description category to count: V1 itineraries show
    no place descriptions. The report says so.
- **The report** (`app/evaluation/report.py`, `scripts/eval_report.py`) holds:
  - the configuration;
  - one table for the quality metrics, with the previous run's value and the change,
    and one for latency per node;
  - the robustness cases, each with whether its fault happened;
  - the quality cases, with how many runs met the expected outcome;
  - the failures. "Trace" means the run's record in the results file: its node events,
    Planner calls and issues. Nothing goes to LangSmith (§16.8), so there is no other
    trace to link.
  - 10 sampled plans for the developer's 1–5 rating, marked "not rated yet" until
    rated. The same results always sample the same plans.
  - "What this report does not measure".
- **No report is committed without a real run.** Nothing in this task could run the
  quality suite: no model server and no live services were reachable. A report from
  the fake model would present a fake's numbers as the baseline, so none is committed.
  T-402's check waits for one recorded run and three replays against the configured
  model.

## Consequences

- The first real baseline is these commands, run with the stack's model, and then
  committing the fixtures, the results and the report:

  ```
  run_eval.py --record --gpu "…"
  run_eval.py --gpu "…"
  eval_report.py
  ```

- A replay depends on recordings that grow stale. The report prints each recording's
  date. Record again when the datasets or adapters change.
- In replay, a route the recording lacks is either new live data or a labelled
  estimate. The route-coverage figure shows which, so replays with and without
  `--live-routes` can differ there.
- The runner imports the robustness harness from `tests/eval`. It runs from a repo
  checkout (`apps/api`), never from the API image, which has neither `tests/` nor
  `eval/`.
