# ADR 0013: The planning graph, its first nodes, and our own MongoDB checkpointer

- Status: accepted
- Date: 2026-12-22
- Related: blueprint §8.2, §8.5, §8.7, §10.1, §10.2, §10.3, §10.5, §10.6, §11.1,
  §13.3, §16.8, §17, §S6; PLAN-02, PLAN-07; tasks T-121, T-122; risk K8; ADRs 0007,
  0010, 0011, 0012

## Context

T-121 starts the planning workflow (PLAN-02): typed state, the load-context,
research, weather and cost nodes, and checkpoints in MongoDB after every node, so a
worker that crashed resumes where it stopped when arq runs the job again (§13.3).
The checkpointer has to work with LangGraph's `BaseCheckpointSaver` contract, run
on our async PyMongo client, expire after 30 days (§10.6, §11.1), and never put
user data into the trace service LangGraph can report to.

## Decision

### Dependencies

- `langgraph>=1.3.5,<1.4` and `langgraph-checkpoint>=4.4.1,<4.5`, pinned to a minor
  line because graph and checkpoint APIs change between releases (risk K8). The
  user approved adding them. LangGraph brings `langchain-core` and `langsmith`;
  `langsmith` brings `httpx2`. Starlette's `TestClient` prefers `httpx2` when it is
  installed, so two test files now type their responses as `httpx2.Response`.
- **No published MongoDB saver.** `langgraph-checkpoint-mongodb` adds the LangChain
  MongoDB stack and a second driver. Ours is about 200 lines on the client we already
  use (`app/planning/checkpointer.py`).

### The checkpointer

- It follows LangGraph's `InMemorySaver`, and a test holds it to that. Real graph
  runs are recorded on `InMemorySaver`, replayed into MongoDB, and every read must
  give the same answer: latest, by id, list, `before`, `limit`, metadata filters,
  pending writes and delete. One of those runs is stopped part-way.
- Two collections, both with a TTL index on `created_at` (30 days):
  - `checkpoints`: one document per checkpoint, unique on (thread_id,
    checkpoint_ns, checkpoint_id). It holds the checkpoint with its channel values
    and its metadata, each as the serializer's `(type, bytes)`. Storing the values
    inline, rather than as per-version blobs as `InMemorySaver` does, gives the same
    reads. It costs some repetition, which is small for a thread of about 10
    checkpoints.
  - `checkpoint_writes`: pending writes, unique on (thread, ns, checkpoint, task,
    idx). An ordinary write is kept once and a special one (error, interrupt) is
    replaced, as `InMemorySaver` does.
- Async only, because the worker runs `ainvoke`. The sync methods raise
  `NotImplementedError` (the base class's behaviour). Versions are strings, as in
  `InMemorySaver`.
- **The serializer has a strict allowlist**: `JsonPlusSerializer` with
  `allowed_msgpack_modules=STATE_TYPES`. Without it the default is permissive and
  would revive any class named in a stored document. It rebuilds a Pydantic model as
  `cls(**model_dump())` and silently falls back to an unvalidated copy when that
  fails. So every state model must rebuild from its own dump: no field aliases, and a
  test round-trips each one.
- The thread id is the job's own id. Only the worker reads checkpoints, and the job's
  owner was checked before it was queued.

### The graph and the runs

- `load_context → research_places → fetch_weather ∥ estimate_costs → cluster_days
  → planner ⇄ validate → END` (T-122 added `cluster_days`, after both parallel
  branches; T-123 the Planner, ADR 0014; T-124 `validate` and revision routing, ADR
  0015). Node names are
  §S6's stage names, which the planning screen shows. LangGraph forbids a node and a
  state key with the same name, and §S6's `fetch_weather` writes `weather`, so they
  never clash.
- The state is a `TypedDict` of Pydantic models (`context`, `candidates`, `weather`,
  `costs`, `clusters`, `draft`, `attempts`, `issues`), and each node returns only its
  own keys. The services and the
  job are LangGraph's runtime context, which is not checkpointed and is rebuilt on
  resume.
- Runs use `durability="sync"`: each checkpoint is written before the next step
  starts. In a run, the input checkpoint is followed by one per step. A step's
  results are saved against the checkpoint it ran from, so a parallel branch that
  finished keeps its result when its sibling's worker dies.
- On a job's second attempt: a thread with steps left resumes (`ainvoke(None)`). A
  finished thread is read, not re-run. A thread that never started starts.
  A run waiting at human review is read too, not re-run. The review job (T-130,
  ADR 0017) resumes it with `Command(resume=…)` on the same thread.
- **Tracing is off whatever the environment says**: each run is wrapped in
  `langsmith.tracing_context(enabled=False)`. We checked that with
  `LANGSMITH_TRACING=true`, LangGraph creates a LangSmith tracer and posts the run,
  state included. §16.8 forbids that for prompts and trip data. A test sets the
  variable and checks that nodes run untraced.
- Until the save-version node existed, a run that got this far failed
  `save_not_ready` (named `planner_not_ready` before T-123 added the Planner, ADR
  0014). T-125 (ADR 0016) replaced it: the run now ends by saving a version, and the
  job's result is its id.

### Nodes (§10.2)

- **Load context** reads the stored trip through the API's `Trip` model.
  - A trip that is missing, unreadable or has inconsistent dates fails
    `trip_invalid`. An Insufficient trip fails `coverage_insufficient`.
  - A curated trip whose dataset is gone, unreadable or no longer audited is planned
    without it: no prices and default visit times, logged as `dataset_missing`.
  - Search area: the dataset's centre and radius for a curated trip, otherwise the
    trip's point and `PLACES_RADIUS_M`. This is the area coverage was judged on.
- **Research places** fails `places_unavailable`:
  - when Overpass is still down after the adapter's two retries ("Place data is
    unavailable right now…");
  - when there are fewer than the Map-only minimums of 15 sights and 15 places to eat
    ("There isn't enough map data…"; retrying would not help).

  Visit times come from the dataset's own durations, else the seeded shared defaults.
  Both are labelled "Typical visit time", type `curated`, status `estimated`, and
  medium confidence within 6 months of review, then low (§8.2). Missing defaults are
  an operator error (`durations_missing`), not a guess. Candidates keep only the OSM
  tags later steps read.
- **Weather** never fails. Days it can't fill are unavailable.
- **Cost estimates** never fails (§17).
  - It gives the trip's tier rates for stay, meals, taxi, auto-rickshaw and transit,
    in the destination's currency and in minor units (rounded half up).
  - It gives each sight's entry fee, both domestic and foreign. A fee matches by OSM
    id or a merged duplicate's id. OSM `fee=no` makes it free, sourced to OSM.
    Otherwise the fee is `no_fee_data`.
  - It gives the exchange rate to the trip's currency. A failed rate keeps local
    amounts and marks the conversion unavailable.
  - Map-only: every value is unavailable with reason `no_cost_data`.
  - The budget formulas belong to T-125.
- **Cluster into days** (T-122) never fails.
  - The best 100 sights (OSRM's table limit) get a road matrix. When OSRM fails, the
    adapter's labelled straight-line estimate stands in (ADR 0007). `clusters` records
    which one was used, and the completed message says when times are estimates.
  - k-medoids on road distance (the average of the two directions, in whole metres),
    with k = trip days and PAM's BUILD start. Every place joins its nearest centre,
    so a neighbourhood stays on one day; days are not evened out. A day with fewer
    than twice its pace's stops (or an equal share of a thin pool) takes the places
    cheapest to move, along chains of moves between days.
  - Each day offers the Planner its best 12 sights and its 6 nearest places to eat
    (§10.5). A place to eat goes to one day only.
  - Each day's `suggested` stops are its best sights in score order, each inserted
    where it adds least travel (the later position on a tie, keeping score order),
    while the day stays within its pace and the critic's travel warnings (§10.4).
    That proves every day can be planned within its limits, and gives a fallback
    order. Travel follows the trip's transport; legs up to 1.5 km are walked (§8.5).
  - Deterministic: the result doesn't depend on the order places arrive in.
- **Progress** (PLAN-07): every node reports `node.started`, and `node.completed`
  with a message from real counts; labels and completed messages use §S6's wording.
  An expected failure reports `node.failed` with its §17 message and code. An
  unexpected one reports `node.failed` with a generic message and `internal_error`.
  Cancellation (a worker shutting down) reports nothing, and the run resumes.

### Starting values (tuned in the baseline, §19)

| Rule | Value | Basis |
| --- | --- | --- |
| Pace: minutes of visits + travel a day | relaxed 240, balanced 300, packed 420 | §10.3's example gives balanced 300 |
| Pace: sights a day | relaxed 3, balanced 4, packed 6 | — |
| Pool kept per trip day | 20 sights, 10 places to eat | Above §10.5's ~12 and ~6 shown to the Planner |
| Score | 0.7 × share of the trip's interests served + 0.3 × closeness | Ties go to the nearer place, then the smaller id |
| Closeness | 1 at the centre, 0 at the radius | — |
| Shown to the Planner per day | 12 sights, 6 places to eat | §10.5 "about 12 attractions and 6 restaurants" |
| Fewest sights a day's group holds | 2 × the pace's stops (at most 12) | Room for the Planner and the critic's swaps |
| Suggested day: travel share | ≤ 30% of visit + travel minutes | §10.4 warning threshold |
| Suggested day: longest leg | ≤ 60 minutes | §10.4 warning threshold |
| Walked leg | ≤ 1.5 km, whatever the transport | §8.5 |

Interest per kind of place is a fixed table (`app/planning/rules.py`). A museum's
`museum=*` subject can add `art` or `history`.

### Curated data at run time

The worker reads datasets and the shared defaults from MongoDB, never from files.
The API image has no `data/` folder, and the path lookup in `dataset.py` assumed
the repository layout. The seed script now also writes the defaults as one
document with the reserved slug `_defaults`. It has no `tier`, so it never counts as
a destination.

## Consequences

- A clean planning run leaves 8 checkpoint documents now (about 10 once all nodes
  exist; each revision adds 2), plus their writes. Both expire after 30 days.
- A crashed run resumes without repeating finished nodes: no second Overpass query,
  rate lookup or LLM call.
- Upgrading LangGraph past the pinned minor version means re-running the
  checkpointer comparison test first.
- Still open, for T-125: the trip has no "visiting as a resident" setting, so the
  budget can't yet choose between domestic and foreign fees. The cost node keeps
  both.
