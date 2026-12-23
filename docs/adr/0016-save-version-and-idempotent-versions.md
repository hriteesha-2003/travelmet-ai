# ADR 0016: Saving the itinerary version, once per job

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.5, §8.7, §10.2, §11.1–§11.4, §13.3, §17, §S6; BUD-01–03,
  BUD-07, ITIN-10, ITIN-11, MAP-02, MAP-06, PLAN-08; task T-125; ADRs 0007, 0013, 0015

## Context

T-125 adds the graph's last node, `save_version`. It turns the checked draft into the
stored itinerary version of §11.4: budget, legs, route lines, day notes and the
critic's issues, with status `proposed` or `needs_review`. Its check: a retry does
not duplicate a version (§17: "save is idempotent per job and attempt").

## Decision

### The node and the graph

```
… → planner ⇄ validate → save_version → END   (T-130 interrupts here for review, ADR 0017)
```

- `validate` goes to `save_version` when no revision is due. So does `planner`, when
  its attempts are used up and a checked draft exists.
- The node asks OSRM for each day's route line through its stops in order. The
  adapter falls back to straight segments labelled approximate (MAP-06). It builds
  the version, stores it, and sets `trips.current_version_id` (§11.3).
- The job's result is the version id from the new `saved` state key. The
  `save_not_ready` placeholder is gone. The job runner still sets the trip to
  `in_review`.
- Stage wording follows §S6: "Calculating budget and routes", then "Itinerary ready
  for review". The event data holds the version id, number, status and issue counts.

### Building the version (`app/planning/version.py`, pure)

- **Stops**:
  - name and position from OpenStreetMap;
  - visit minutes from the curated or derived value;
  - the price per person. For a sight it is the entry fee the budget counts: the
    higher of domestic and foreign, as in ADR 0015. For a place to eat it is the
    cost index's price for the slot's meal (morning breakfast, afternoon lunch,
    evening dinner).
- **Why lines**:
  - `llm_generated` with the provider and model named;
  - `derived` when the critic replaced the line with a template (ADR 0015).
- **Ids**: `act_d{day}s{n}`, so a rebuilt version has the same ids.
- **Links**: OpenStreetMap always, plus the place's own `website` and `wikipedia`
  tags when they are valid http(s) links.
- **Legs** come from the same per-day road tables the critic measured
  (`Travel.leg`), so what is shown is what was checked. The distance's source is
  OSRM, or the straight-line estimate. Walking and transit minutes are `derived` from
  it, rounded up to whole minutes.
- **Weather** is the day's sourced value. It is unavailable, with its reason, when
  there is no temperature to show.
- **A trip day the draft lacks** is kept as an empty day titled "Day N", from a
  template. This happens when every revision failed (§10.5). The version always
  covers the trip, and the critic's consistency finding says why the day is empty.
- **Status**: `needs_review` while any finding is critical, otherwise `proposed`.
  All findings are stored as issues, info included (§10.4).

### Day notes (`app/planning/notes.py`, ITIN-10)

Templates over data, never the model. Each note is a `Fact[str]` with a `derived`
source that lists its inputs:

- "About 2.5 km of walking today": walked legs added up, to the nearest half
  kilometre, from 1 km;
- "Rain is likely: a 60% chance in the forecast", or for a historical day "It rained
  on this date in 45% of recent years", from 40%;
- "Early start: the first stop is at 08:30", before 09:00;
- "Some travel times today are estimates: no road route was available", when a leg
  is a straight-line estimate.

The thresholds are starting values in `app/planning/rules.py`.

### The budget (BUD-01–03, BUD-07)

- **§11.4's `by_category` map becomes `lines`.** Each line holds its category, its
  amount as `Fact[Money]` (low, typical, high), and its unknown count. A map of
  numbers can't carry each line's status and source, which BUD-03 asks for.
  - A line's source is `derived` and named after its §8.5 formula. Its inputs are
    the cost-index, OSM, OSRM and FX sources it used.
  - A line in which nothing has a price is unavailable ("no_price_data"), never 0.
  - The golden fixtures were updated to the new shape.
- **Totals**:
  - typical, low and high;
  - per person;
  - remaining and utilisation against the trip's budget;
  - the unknown count, for the completeness note.
- **Currency**:
  - Same currency: no conversion, and `fx` is absent (§11.4).
  - Another currency: every amount is converted at the stored Frankfurter rate. The
    rate's date is now stored on `fx` (§8.5). Since T-129 the totals are the sum of
    the converted lines, not the converted total, so they agree to the minor unit
    (ADR 0021).
  - No rate: the budget stays in the local currency, and remaining and utilisation
    are null, because the trip's budget can't be compared with it (§17 "FX
    unavailable"). The schema now enforces this pairing.
- **Map-only** (§8.7): `budget` is null ("cannot estimate"). Every price is
  unavailable with its reason.

### Idempotent save (`app/modules/itinerary/repository.py`)

- **Indexes on `itinerary_versions`**:
  - unique (trip_id, version);
  - user_id;
  - unique `generation.job_id`, partial to documents that have one, so edits and
    restores (P1) are not limited.
- **`save_generated`** looks for the job's version first and returns it if found.
  Otherwise it takes the trip's next number and inserts. A duplicate-key error
  means another writer saved this job, or took this number, first. It then looks
  again. Every query filters on `user_id`, and a document built for another user,
  trip or job is refused.
- **Per job, not per worker try.** The spec's "per job and attempt" is met by the
  job id: a job's retry after a crash (§13.3) is the same job. A new generation is a
  new job, and so a new version.
- **The crash case**: a worker dies after the insert but before the step's
  checkpoint. arq runs the job again, the graph repeats only `save_version`, and the
  repository returns the stored version. The trip is pointed at the same id again,
  which is harmless.

## Consequences

- A clean run now leaves 9 checkpoint documents and makes 1 + 2 × days routing
  calls: the pool's matrix, one table per day, and one route line per day. All are
  cached.
- A version saved just before the whole-job timeout fires stays stored while the
  job fails `job_timeout`. It is complete, not partial, so §13.3's "partial results
  are not saved" holds. But the job service puts the trip back to the status it had
  before the job (`draft` for a first plan), while `current_version_id` already
  points at that version. That window is the last few milliseconds of a 10-minute
  job. T-130 left it as is (ADR 0017): no UI path leads to that version, and the
  next generation replaces it.
- Tests:
  - tests/unit/test_planning_save.py: the crash-and-retry run, re-reading a finished
    run, numbering, every saved field, FX with and without a rate, Map-only,
    `needs_review`, the empty day, route lines and notes;
  - tests/integration/test_versions_mongodb.py: four concurrent saves for one job
    store one version; numbering per trip; ownership.
- Later, in T-130 (ADR 0017):
  - `GET /trips/{id}/versions` and `GET /versions/{vid}` (§12.2) were added,
    because the review bar needs them;
  - the review interrupt was added after this node;
  - the budget model was renamed `ItineraryBudget`, so the trip's `Budget` keeps
    its name in the OpenAPI contract.
