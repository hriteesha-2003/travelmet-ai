# ADR 0068: The final evaluation, compared with the M2 code

- Status: accepted
- Date: 2026-12-26
- Related: blueprint §19.3, §19.4; tasks T-402, T-414; ADRs 0026 (the dataset), 0027
  (the runner and report), 0055 (long trips), 0067 (the added destinations)

## Context

T-414 is the final evaluation run and report update. Its check is "Report compares with
the M2 baseline". The M2 baseline is T-402's run, and it was never made: no model was
available. The runner and report generator exist (ADR 0027), but three things stood in
the way of a fair comparison:

- The report compared every metric with "the run before it". It used all the cases
  each run had, and since M2 the dataset has gained E31–E39.
- A results file was named by date and commit only. A second run of the same commit on
  the same day replaced the first, and no file said which suite it ran.
- Nothing showed whether the two runs had the same model, settings, machine and
  recordings. Without that, a change can't be put down to the code.

## Decision

- **The M2 baseline is run from the M2 code, now.** Check out commit `2e1735f` (T-412,
  the last M2 task) beside the current code. Run it on the same recordings, model and
  machine as the final run, so the code is the only difference. This is safe because
  both commits ask the services the same questions:
  - the research node's place search is unchanged since `2e1735f`;
  - so are the launch datasets and `eval/cases.yaml`;
  - the context node's changes concern regeneration and learned ratings, and
    evaluation runs use neither;
  - routes depend on the plan, as before. A route that wasn't recorded is the labelled
    estimate, or live with `--live-routes`.
- **The report compares like for like.** It has a section "Compared with" plus a name:
  `--previous-name "the M2 baseline"`. In it:
  - Only the cases both runs have are compared, each side over its own runs of them.
    Cases in one run only are listed and left out.
  - Each setting that must match is checked: model, quantisation, parameters,
    temperature, seed, data mode, recordings and machine. If one differs, the report
    says the comparison isn't like for like. The prompt version is part of the code,
    so it may differ.
  - Robustness: recovery over the shared cases, and each case whose result changed.
  - Cases whose scenario text changed are flagged.
  - External API success rates aren't compared, because they describe the services
    on the day.
  - This run's own metric table no longer has comparison columns.
- **A results file says what ran, and is never overwritten.**
  - Each file records `suite` and `cases`.
  - A full run keeps §19.4's name, `<date>-<commit>.json`. A run of one suite is
    `<date>-<commit>-<suite>.json`, and a run of chosen cases `-cases.json`.
  - The runner won't start if its file exists, so an hour's run can't end in a clash.
  - `LONG_TRIPS_EVALUATION` accepts the new names (a long-suite run is `-long.json`).
  - The default report is of the latest full run, compared with the full run before
    it. Files from before T-414 don't say which suite they ran, and count as full
    runs, which is what that runner wrote by default.
- **The report lists the cases that were held back.** Those are ADR 0067's cases whose
  destination isn't marked Curated yet.
- **Description coverage stays unmeasured.** The note now says why: evaluation runs
  plan without Wikipedia. Counting would show 0%, and "measured as zero" must not look
  like "not measured" (ADR 0027). Which descriptions a run asks for depends on the stops
  the model picks, as routes do, so recording them needs a rule for misses first. The
  M2 code shows no descriptions, so there would be nothing to compare it with anyway.
- **No report is committed from a machine without a model,** as in T-402. The
  robustness suite already runs in CI on every push.

## Consequences

- The tooling was checked on real results: the robustness suite, run at `2e1735f` and
  at the current code, passes 12 of 12 in both. The report read the M2 runner's file
  and found no case changed.
- T-414's check isn't met yet. It needs a model to run the M2 code and the current code
  on the same recordings. The steps are in
  [architecture.md](../architecture.md#evaluation).
- The M2 run is reported "with uncommitted changes": the recordings copied in aren't
  part of the M2 commit.
- Targets for the next iteration are set only after the comparison, and recorded as a
  decision (§19.4 step 5).
