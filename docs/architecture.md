# Architecture

How Travelmet AI fits together. The specification ([blueprint-v1.2.md](blueprint-v1.2.md))
says *what* it must do. The decision records ([adr/](adr/README.md)) say *why* each
choice was made. This page is the map between them. Section numbers (§) refer to the
blueprint, and task numbers (T-xxx) to its task list.

## The pieces

```mermaid
flowchart LR
  browser[Browser<br/>React app] -->|/api/*, same origin| web[nginx or Vite<br/>static files + proxy]
  web --> api[API<br/>FastAPI]
  api --> mongo[(MongoDB)]
  api --> redis[(Redis)]
  worker[Worker<br/>arq + LangGraph] --> mongo
  worker --> redis
  worker --> llm[LLM<br/>Ollama or OpenAI-compatible]
  api --> photon[Photon<br/>place search]
  worker --> osm[Overpass · OSRM<br/>Open-Meteo · Frankfurter]
```

- **Web**
  - Locally: Vite. In Docker: the production build behind nginx.
  - Both forward `/api/*` unchanged, so the browser talks to one origin. The refresh
    cookie (path `/api/v1/auth`) and the progress stream need no CORS.
- **API**
  - Handles accounts, trips, destination search, starting jobs, reading versions and
    streaming progress.
  - It never calls the LLM.
- **Worker**
  - Runs plans in the background.
  - It's the same image as the API, started with
    `arq app.workers.settings.WorkerSettings` (ADR 0001).
- **MongoDB** holds every record.
- **Redis** holds:
  - the job queue;
  - rate-limit counters;
  - a doorbell that tells open progress streams to look for new events.

## Backend layout (`apps/api/app`)

Every feature module has the same three layers:

- **router:** parses, calls the service, responds;
- **service:** the rules;
- **repository:** the only code that touches MongoDB.

Every query on user-owned data takes the `user_id`. So another user's trip, job or
version is simply not found: `404`, the same as a missing one (§16.2, AUTH-04,
ADR 0035).

| Package | What it holds |
| --- | --- |
| `modules/auth` | Register, log in, refresh, log out, the demo sign-in, change and reset passwords (ADR 0002, 0003, 0023, 0042) |
| `modules/trips` | Trips: create, list in groups, read (ADR 0005) |
| `modules/destinations` | Place search with coverage tier, curated datasets, coverage checks, the cheapest plan and each budget band's amount (ADR 0004, 0009, 0010, 0041) |
| `modules/jobs` | Starting plans, regenerating a day or the whole trip with a modifier, job status, the event log and its stream, model-call metrics (ADR 0011, 0012, 0028, 0047, 0048) |
| `modules/itinerary` | Versions: read, list, review, and the rules for changes: in place or a new version (ADR 0016, 0017, 0043); editing a stop, with the budget worked out again in code (ADR 0044); reordering (ADR 0045); replacing a stop from the trip's kept candidates, `trip_candidates` (ADR 0046) |
| `modules/users` | The signed-in user's own data: saved preferences, profile, deleting the account and everything it owns (ADR 0040, 0042) |
| `modules/demo` | The read-only demo account and its recorded trips (ADR 0023) |
| `planning/` | The planning graph, the critic, budget, travel times, the Planner prompt (ADR 0013–0015) |
| `llm/` | The provider interface, its Ollama and OpenAI-compatible adapters, structured output with one repair, and the call log (ADR 0014, 0028, 0034) |
| `integrations/` | Photon, Overpass, OSRM, Open-Meteo and Frankfurter adapters, with caching and fallbacks (ADR 0004, 0006–0008) |
| `core/` | Settings, the error envelope, logging, rate limits, ownership (ADR 0035), the source model (ADR 0033) |
| `workers/` | The arq worker that runs the graph |
| `evaluation/` | The evaluation cases, runner, metrics and report (ADR 0026, 0027) |

**Errors.** Every error has the same shape:
`{"error": {"code", "message", "details", "request_id"}}`. The `code` is stable and
the message is safe to show (§12.3).

**Settings.** Every setting comes from the environment, and `.env.example` lists them
all.

## A plan's life

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as API
  participant Q as Redis (queue)
  participant W as Worker
  participant M as MongoDB
  B->>A: POST /trips/{id}/generate
  A->>A: ownership, dates, coverage, one job per trip, limits
  A->>M: job (queued), event job.queued
  A->>Q: enqueue
  A-->>B: 202 {job_id}
  B->>A: GET /jobs/{id}/events (SSE)
  W->>Q: take the job
  loop each graph node
    W->>M: checkpoint, event node.started / node.completed
    W->>Q: ring the doorbell
    A-->>B: the new events
  end
  W->>M: itinerary version (proposed or needs_review)
  A-->>B: job.awaiting_review {version_id}
  B->>A: POST /versions/{vid}/review {approve | reject}
  A->>Q: resume_review job
  W->>M: version and trip approved (or rejected)
```

1. **Create a trip.** Destination search goes to Photon (cached). Each result comes
   with its **coverage tier**:
   - **curated:** our cited datasets for Kolkata, Jaipur and Singapore, prices
     included. Mumbai and Bangkok have datasets too (T-413), which count as
     map_only until a person approves them (§8.8);
   - **map_only:** enough OpenStreetMap places to plan, but no prices;
   - **insufficient:** too few places. The app explains this instead of planning.
   - **unchecked:** not counted yet. It is checked again before planning.
2. **Start planning.** `POST /trips/{id}/generate` checks, in order:
   - the trip is yours, its dates are ahead and its tier allows planning;
   - no job is running for it;
   - planning is on for this server;
   - the per-user and server-wide limits.

   It then saves the job, writes the first event, queues the job and answers
   `202 {job_id}` (ADR 0011). If the queue is down, the job fails at once, so no job
   waits for a worker that will never run it.
3. **Follow it.** The browser reads `GET /jobs/{id}/events`, a server-sent event
   stream that resumes after `Last-Event-ID` with no gaps or repeats. If streaming
   fails, it polls `GET /jobs/{id}?after=<seq>` every 3 s.
   - MongoDB holds the event log. Redis pub/sub is only a doorbell, so a lost ring
     delays an event but never drops one (ADR 0012, 0018).
4. **The graph runs** (next section). The worker saves a checkpoint after every node.
   A crashed job resumes where it stopped, and a repeated save never makes a second
   version (ADR 0013, 0016).
5. **Review.** The run pauses at `human_review`, and the trip is `in_review`.
   - `POST /versions/{vid}/review` starts a short `resume_review` job that continues
     the same run.
   - Approving makes the version and the trip `approved`.
   - Rejecting returns the trip to `draft`, or to its earlier approved plan.
   - A `needs_review` version needs `acknowledge_issues: true` to be approved (ADR
     0017).

The trip assistant runs the same way (ADR 0058): a question queues an `assistant` job,
and its answer arrives as `assistant.delta` events on the same stream. An answer
never changes the trip; a change goes through Apply.

Status words follow §11.2:
- **Trips:** `draft`, `planning`, `in_review`, `approved`.
- **Versions:** `proposed`, `needs_review`, `approved`, `rejected`, `superseded`.
- **Jobs:** `queued`, `running`, `succeeded`, `failed`, `cancelled`.

## The planning graph

```mermaid
flowchart LR
  load_context --> research_places
  research_places --> fetch_weather & estimate_costs
  fetch_weather & estimate_costs --> cluster_days --> planner
  planner -->|valid draft| validate
  planner -->|broke the schema, attempts left| planner
  planner -->|out of attempts| save_version
  validate -->|critical issues, attempts left| planner
  validate -->|clean, or fixed| save_version
  save_version --> human_review --> apply_decision
```

| Node | Does | LLM? |
| --- | --- | --- |
| `load_context` | Reads the trip, the destination and its dataset, and the kinds of place the traveller's ratings agree on | no |
| `research_places` | Gets candidate places from OpenStreetMap (Overpass, one batched query, cached 7 days), each with a typical visit time and a score from interest match and distance, nudged by what the traveller's ratings agree on (ADR 0062). Too few places fails the job `places_unavailable` | no |
| `fetch_weather` ∥ `estimate_costs` | Forecast or 10-year typical weather (Open-Meteo); the curated prices for the stay tier, converted with Frankfurter's rate. Neither fails the job: a missing value stays unavailable | no |
| `cluster_days` | Groups the candidates into nearby areas, one per day, by road distance. It uses an OSRM matrix, or the labelled straight-line estimate, and k-medoids | no |
| `planner` | **The one LLM step.** It arranges the given candidates into days and slots, with a "why" line for each stop | **yes** |
| `validate` | The deterministic critic: opening hours, travel time, meals, budget, and only ids from the candidates. It auto-fixes what it can and sends back only the days with critical issues. It calls no external service | no |
| `save_version` | Gets each day's route line from OSRM (or straight segments, labelled approximate), works out the budget, legs and day notes in Python, and saves the version as `proposed`, or `needs_review` while a critical issue is open | no |
| `human_review` → `apply_decision` | Waits for you, then applies your decision | no |

There are at most 3 Planner attempts and 6 LLM calls: one answer, plus one schema
repair, per attempt (AC-04).
- The Planner may only use ids from the candidates it was given. An unknown id is
  treated as a broken answer, never added to the plan (ADR 0014).
- Its request carries no name, email, user id or other personal data. Trip notes are
  scrubbed of emails and phone numbers and sent as data, not instructions (PLAN-16).

## Data you can check

The rule behind every screen: **every factual field is `{value, source}`**, and
nothing is made up. Validators enforce it, so a value that breaks it can't be stored
(ADR 0033).

- **A source** (`core/provenance.py`) says where a value came from and when.
  - Its type is `osm`, `curated`, `cost_index`, `api_live`, `derived`, `user_input`,
    `llm_generated` and a few more.
  - Its status is verified, estimated, forecast, historical or unavailable.
  - It carries the licence and attribution where they're required: "© OpenStreetMap
    contributors" on all OSM data.
- **Unavailable is a value, not a gap.** If a service fails or a price isn't known,
  the field says so, with a reason.
  - It is never shown as zero, and never counted in a total as if it were.
  - The budget says how many items it left out.
- **Fallbacks are labelled:**
  - a straight-line travel estimate when OSRM can't route;
  - "typical for these dates" weather beyond the forecast range;
  - "conversion unavailable" when there's no exchange rate.
- **The LLM supplies only** the arrangement and the "why" lines, sourced
  `llm_generated`. Prices, hours, distances and weather come from data, never from the
  model.
- **Curated datasets** (`data/destinations/*.yaml`) cite a reference for every
  number. `seed_destinations.py --check` refuses any uncited value, and CI runs it
  (ADR 0010).

**Caching.** Answers from the public services are cached in MongoDB's `cache`
collection:
- Photon: 30 days.
- Overpass and OSRM: 7 days.
- Forecasts: 3 hours. Climate data: 30 days.
- Exchange rates: 12 hours.

Each adapter retries twice with backoff, keeps to its service's polite request rate,
and sends a User-Agent with `CONTACT_EMAIL` (DATA-12).

## Storage (MongoDB)

| Collection | Holds |
| --- | --- |
| `users`, `refresh_tokens` | Accounts (argon2id hashes); one row per refresh token, rotated on use, with reuse detection |
| `trips` | What the traveller asked for, and the trip's status |
| `itinerary_versions` | Each plan: days, slots, budget, issues and how it was made. Edited in place only while under review; otherwise a change is a new version (ADR 0043) |
| `trip_candidates` | The latest generation's candidates for a trip, ready to replace a stop (ADR 0046). Kept until the trip or account is deleted |
| `jobs`, `job_events` | Background jobs and their numbered progress events |
| `checkpoints` | The planning graph's state after each node, per job |
| `llm_calls` | One record per model call: model, tokens, latency, outcome. No prompt or answer text. Kept 90 days |
| `user_preferences` | One document per user: styles, interests, budget band, stay tier, transport, pace, accessibility flags |
| `password_resets` | Hashes of reset links: single use, deleted after 30 minutes |
| `conversations` | The trip assistant's chat, one document per trip and user, the newest 200 messages. Deleted with the trip or account, or 180 days after the last message (ADR 0056) |
| `feedback` | Thumbs up or down on a stop, a plan or an assistant reply, with an optional reason from a fixed list: one per user per target. A stop's rating keeps what the place was. The user's, not the trip's: kept when a trip is deleted, removed with the account (ADR 0061) |
| `destinations` | The seeded curated datasets and shared defaults |
| `cache` | Answers from the public services, with expiry |

## Limits and security

- **Sessions** (ADR 0003):
  - a 15-minute access token, sent as a bearer header;
  - a 7-day refresh token in an HttpOnly cookie, rotated on every use. Reusing an old
    one ends the whole session family;
  - refresh and logout need a custom header and an `Origin` from `WEB_ORIGINS`, and
    the cookie is SameSite=Strict (CSRF, §16.1).
- **Ownership:** another user's resource is `404` (§16.2).
- **Rate limits** (§16.3, ADR 0011, 0029), as sliding windows in Redis:
  - 5 plans per user per hour;
  - 60 destination searches per user per minute;
  - the server's daily cap, `LLM_DAILY_GENERATION_CAP`. With `0`, planning is off
    (ADR 0032).

  Past a limit the API answers `429 rate_limited` with `Retry-After`.
- **The demo account** is read-only in the service layer: `403 demo_read_only`
  (ADR 0023).
- **CORS** allows only `WEB_ORIGINS`. In production these must be https, and the
  cookie Secure.
- **Headers** (ADR 0039):
  - the web image sends a Content Security Policy (scripts only from the app;
    images also from the tile server), `nosniff` and a strict referrer policy;
  - the API sends its own, with `no-store` on every `/api/` answer.
- **Logs** hold ids, routes and codes. The JSON formatter also masks secret fields,
  emails and tokens, and Pydantic's echoed input.
- **Dependency audits:** `pip-audit` and `npm audit` run in CI.
- **Tests** (ADR 0025):
  - `tests/security/inventory.py` lists every API route. A new route fails the tests
    until it's classified.
  - The security tests cover cross-user access, token reuse, CORS, the LLM payload
    allowlist and injection through OSM names. Every write route also names the test
    proving the demo can't make it.
  - [security.md](security.md) maps every check to its tests.

## Web app (`apps/web`)

React with TypeScript, Tailwind and shadcn/ui on Radix. Routes are in
`src/app/routes.tsx`:

| Path | Screen (§14) |
| --- | --- |
| `/` | S1 Landing: search, how it works, "Try the demo" |
| `/login`, `/register`, `/forgot-password`, `/reset-password` | S2, with password reset by link (ADR 0042) |
| `/onboarding` | S3 Onboarding after sign-up: six skippable questions, then a review (ADR 0041) |
| `/dashboard` | S4: your trips in tabs |
| `/trips/new` | S5 Create trip: starts from saved preferences, with a live summary beside the form, or a bottom sheet on phones |
| `/profile` | S11 Profile: name, preferences, travel history, password, delete account (ADR 0042) |
| `/trips/:id/planning/:jobId` | S6 Planning: stages as they happen, failure and retry, model calls |
| `/trips/:id/review` | S7 Review: the workspace with the review bar |
| `/trips/:id` | S8 Itinerary workspace: days, map (S8) and budget (S9) |
| anything else | S14: Page not found |

- **Data:**
  - TanStack Query, over `apiFetch` (`src/lib/api/client.ts`), which adds the access
    token and refreshes it once on `401`;
  - types generated from the API's OpenAPI spec (`npm run gen:api`), never written by
    hand.
- **Honest-data components** (`src/design-system/honest-data/`, ADR 0022): source
  badge, unavailable value, range, completeness note, coverage banner, issue callout.
  The browser adds nothing up: every total comes from the API.
- **Map** (ADR 0020): Leaflet with OpenStreetMap tiles, numbered pins in day colours,
  and dashed "approximate" lines where there's no route geometry. Tiles come from
  `tile.openstreetmap.org`. Read the ADR before sending real traffic there.
- **Design tokens** live in `src/index.css`, and the primitives in
  `src/design-system/primitives/`: shadcn/ui components restyled with the tokens.
  - To add a component, run `npx shadcn@4 add <name>`, then check `package.json` for
    any package it added. New dependencies need agreeing first.
  - `/styleguide` shows every token and component.
- **Checks:**
  - axe on every P0 screen and contrast from the tokens (ADR 0030, and
    [accessibility.md](accessibility.md));
  - no sideways scroll at 360, 768 and 1280 px in headless Chrome (ADR 0031, AC-16).

**Shared fixtures.** `packages/contracts/fixtures/itinerary/` holds golden plans.
The API's schema tests validate them, and the web tests render them, so both sides
agree on the shape.

## Evaluation

`eval/cases.yaml` holds the 30 cases of §19.2 (ADR 0026). Each is a trip as a
traveller would enter it, and the outcome it must reach.

- **Robustness, E19–E30**, run in CI.
  - Each case goes through the real graph, with a fake model and services that fail
    as the case says: Overpass, OSRM, Open-Meteo or Frankfurter down, or a model that
    answers badly or times out.
  - A control run of the same trip with no fault must not show the result. So a case
    can't pass without its fault.
- **Quality, E01–E18**, run on demand. The configured model runs on recorded API
  answers, 3 times each (ADR 0027). From `apps/api`:

  ```bash
  .venv/bin/python scripts/run_eval.py --record --gpu "none"   # once: record live API answers
  .venv/bin/python scripts/run_eval.py --gpu "none"            # both suites, replayed
  .venv/bin/python scripts/eval_report.py                      # writes docs/eval-report.md
  ```

  A full run's results go to `eval/results/<date>-<commit>.json`. A run of one suite
  or of chosen cases adds its name (`…-added.json`), and no results file is ever
  overwritten. The report is generated from the latest full run, compared with the
  one before it, and never edited by hand. **No baseline has been run yet**, so there
  are no quality numbers.
- **The model server.** Start Ollama with a 16K-token default window, so code that
  sends no `num_ctx` (the M2 code) gets the same window as code that does (ADR 0070),
  and with one request at a time:

  ```bash
  OLLAMA_CONTEXT_LENGTH=16384 OLLAMA_NUM_PARALLEL=1 ollama serve
  ```

  Short of memory, add `OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0`, which
  halves the cache. Use the same settings for every run a report compares.
- **Without a GPU.** A Planner call takes 7–9 minutes on a 4-core laptop CPU (A-09), past
  the 300 s `LLM_TIMEOUT_S` default. Raise it for every run a report compares, and say
  so in the report, with the runs a case:

  ```bash
  LLM_TIMEOUT_S=1800 python scripts/run_eval.py --runs 1 --gpu "none"
  ```
- **Two suites run only when asked for.** They run like the quality suite, but never
  in the default run:
  - **Long trips, E31–E33** (`eval/long-trips.yaml`, `--suite long`): 8–14 days
    (ADR 0055).
  - **Added destinations, E34–E39** (`eval/added-destinations.yaml`,
    `--suite added`): three cases for each destination added through §8.8, Mumbai
    and Bangkok (ADR 0067). The runner skips a destination until a person has
    marked it Curated.
- **The final run is compared with the M2 baseline (T-414).** The baseline wasn't run
  during M2, so it is run now from the M2 code, commit `f8eb332` (ADR 0068 names it
  `2e1735f`, its ID before the commits' author was changed to the owner's personal account). Both runs use the
  same recordings, model and machine, so the code is the only difference (ADR 0068).
  The report compares only the cases both runs have, and names any other setting that
  changed. From the repository root, with a model configured:

  ```bash
  REPO=$PWD
  (cd apps/api && .venv/bin/python scripts/run_eval.py --record --gpu "none")
  git add eval && git commit -m "Evaluation recordings"   # the final run starts clean
  git worktree add ../travelmet-m2 f8eb332                 # the code as M2 left it
  cp -r eval/fixtures ../travelmet-m2/eval/                # the same recordings
  (cd ../travelmet-m2/apps/api &&
    "$REPO/apps/api/.venv/bin/python" scripts/run_eval.py --gpu "none")
  cp ../travelmet-m2/eval/results/*-f8eb332.json eval/results/
  (cd apps/api && .venv/bin/python scripts/run_eval.py --gpu "none")   # the final run
  (cd apps/api && .venv/bin/python scripts/eval_report.py \
    ../../eval/results/<final>.json --previous ../../eval/results/<date>-f8eb332.json \
    --previous-name "the M2 baseline")
  git worktree remove --force ../travelmet-m2   # then commit eval/results and the report
  ```

## Deployment

[deploy.md](deploy.md) covers the public demo (§20):
- web, API and worker images;
- MongoDB Atlas and a managed Redis;
- planning off by default;
- the smoke test for a deployed URL (ADR 0032).
