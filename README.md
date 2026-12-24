# Travelmet AI

Trip planner with one LLM Planner node, deterministic checks and human review.
Spec: [docs/blueprint-v1.2.md](docs/blueprint-v1.2.md).

## Repository layout

```text
apps/api/        FastAPI backend (router → service → repository)
apps/web/        React + TypeScript + Tailwind frontend
packages/contracts/  generated OpenAPI spec and TypeScript types
data/destinations/   curated destination datasets
eval/            evaluation dataset (cases.yaml), recorded API answers, run results
docs/            blueprint, ADRs, evaluation report
spikes/          throwaway experiments (e.g. model_speed.py for A-08/A-09)
```

## Prerequisites

- Git, Docker Desktop (running), Python 3.12+, Node 22+, npm
- Ollama with a local model (see `spikes/model_speed.py` results)

## Setup

_To be filled in as M0 tasks land (T-001 to T-008)._

### Backend

Start MongoDB and Redis first (from the repository root, Docker Desktop running):

```powershell
docker compose up -d --wait mongodb redis
```

Then from `apps/api` (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Then open http://localhost:8000/health (returns `{"status":"ok","database":"ok"}`) or http://localhost:8000/docs.

Trip planning runs in the background worker (T-119), in a second terminal from `apps/api`:

```powershell
.venv\Scripts\arq app.workers.settings.WorkerSettings
```

The worker reads the curated datasets and the shared visit times from MongoDB. Load
them once, and again after editing `data/destinations/`:

```powershell
.venv\Scripts\python scripts\seed_destinations.py
```

Demo mode (T-131): `scripts\seed_demo.py` creates the read-only demo account and loads
the trips recorded in `data/demo/` (see its README). "Try the demo" signs in with
`POST /api/v1/auth/demo`. The demo can read but not create, plan or review: the API
answers `403 demo_read_only`. `DEMO_LIVE_GENERATION=true` lets it plan again (ADR 0023).

`POST /api/v1/trips/{id}/generate` answers `202 {job_id}`. Follow the job's progress on
`GET /api/v1/jobs/{job_id}/events` (server-sent events; send `Last-Event-ID` to resume),
or poll `GET /api/v1/jobs/{job_id}?after=<last seq>` (T-120).
Two limits apply per user (§16.3): 5 generations an hour (`GENERATION_LIMIT`,
`GENERATION_WINDOW_S`) and 60 destination searches a minute (`AUTOCOMPLETE_LIMIT`,
`AUTOCOMPLETE_WINDOW_S`). Past either, the API answers `429 rate_limited` with
`Retry-After` in seconds (T-119, T-404, ADR 0029).
The planning graph (T-121–T-125) runs load context → research places → weather ∥ costs
→ cluster into days → Planner (one LLM call, plus one schema repair if needed) →
validate (the deterministic critic: auto-fix, then re-plan only the days with critical
issues, at most 3 Planner attempts and 6 LLM calls) → save version (budget, legs,
route lines and day notes, all calculated in Python). It saves a checkpoint in MongoDB
after every step, so a crashed worker's job resumes where it stopped, and a repeated
save never adds a second version. The job then ends `succeeded` with the version's id
in `itinerary_versions`, `proposed` or `needs_review`. The Planner needs the LLM
configured by `LLM_*` (Ollama by default); every call is recorded in `llm_calls`.
`GET /api/v1/jobs/{job_id}/llm-calls` returns the job's calls (model, tokens, latency,
outcome) and their totals (PLAT-04, T-403). The planning page shows them under the
outcome, collapsed. Tokens are only what the provider reported: a call without a count
is shown as "not reported" and left out of the sums (ADR 0028).

The run then waits for the user (T-130). `POST /api/v1/versions/{vid}/review` with
`{"decision": "approve" | "reject"}` answers `202 {job_id}`. A `resume_review` job
resumes the same run. Approving makes the version and the trip `approved`. Rejecting
makes the version `rejected` and returns the trip to `draft`, or to its earlier
approved plan. Approving a `needs_review` version needs `"acknowledge_issues": true`.
Read versions with `GET /api/v1/versions/{vid}` and `GET /api/v1/trips/{id}/versions`.
In the web app, a trip in review links to its review page (`/trips/{id}/review`).

Security tests (T-135, §16.10): `tests/unit/test_security_m1.py` names the tests behind
each M1 check. They cover cross-user 404s on every user-owned endpoint, refresh-token
reuse, CORS, the LLM payload allowlist, and injection in OSM names.
`tests/security/inventory.py` lists every API operation; a new route fails
`test_route_inventory.py` until it's listed. CORS allows only `WEB_ORIGINS` (ADR 0025).

Checks: `.venv\Scripts\python -m pytest`, `... -m ruff check .`, `... -m mypy`.
Fast tests only (no MongoDB or Redis needed): `.venv\Scripts\python -m pytest -m "not integration"`.

### Frontend

Needs Node 22.12+ (React Router 7 and jsdom 29 are pinned to support Node 22.12–22.21).
With the API running (Docker or local), from `apps/web`:

```powershell
npm install
npm run dev
```

Open http://localhost:5173 for the landing page (S1, T-132). Its search (where, when,
who, budget) opens Create Trip with those values filled in, and the values survive
signing in on the way. The footer links to About, Privacy and Terms. The About page
(http://localhost:5173/about) has the System status card: API and database health,
fetched through Vite's proxy, which forwards `/api/*` unchanged to `http://localhost:8000`.
Every API route lives under `/api/v1` (blueprint §12.2 paths are relative to it, e.g.
`/api/v1/auth/register`); `/health` is also served at the root for container checks.
http://localhost:5173/styleguide shows the design tokens and every primitive (blueprint §14).

Planning (T-126): a draft trip's card has **Plan this trip**. It starts the job and
opens `/trips/{id}/planning/{jobId}`, where each stage appears as the worker reports
it. The page reads the event stream with `fetch` and falls back to polling. When the
plan is ready, it links to the review page.

Itinerary (T-127): `/trips/{id}` shows the approved plan, or the newest one while none
is approved. `/trips/{id}/review` shows the same workspace with the review bar. Each
day has its weather, notes and Morning, Afternoon and Evening stops, with travel legs
between them. Every value carries a source badge or says "Unavailable". The golden
itinerary fixtures in `packages/contracts/fixtures/itinerary/` are shared: the API's
schema tests validate them, and the web tests render them.

Map (T-128): the itinerary has a Leaflet map with OpenStreetMap tiles, beside the days
on desktop and behind an Itinerary / Map switch on smaller screens. Each stop is a
numbered pin in its day's colour, and clicking one scrolls to its card. Without route
geometry, a day's line is a dashed straight line labelled "approximate". Tiles come
from `tile.openstreetmap.org`; see ADR 0020 before pointing real traffic at it.

Budget (T-129): the Budget view shows the version's typical total with its range,
per person, what's left, a utilisation ring and one bar per cost line, each with its
status, formula and sources. It also shows the conversion rate and date. Every number
comes from the API; the browser adds nothing up. The golden fixtures' budgets follow
the backend's own rules, and a contract test keeps them that way (ADR 0021).

Design system: tokens live in `src/index.css`; primitives in `src/design-system/primitives/`
(shadcn/ui components restyled with the tokens). Add more with
`npx shadcn@4 add <name>`, then check `package.json` for any package it added.
The honest-data components (§14) live in `src/design-system/honest-data/`. These are
SourceBadge, the unavailable value, the range value, the completeness note, the
coverage banner and the issue callout. `/styleguide` shows every state of each
(ADR 0022).

Demo (T-131): "Try the demo" on the login and home pages opens the demo account. A
banner says it is read-only, and the controls it can't use are hidden (ADR 0023).

Accessibility (T-406, NFR-007): `npm test` also runs the automated checks.
- axe-core on every P0 screen, in `src/a11y/`.
- Text and focus contrast from the tokens, in `src/design-system/tokens.test.ts`.

The manual keyboard checklist and its results are in `docs/accessibility.md`
(ADR 0030).

Layout (T-407, NFR-012): after a build, `npm run check:layout` opens every P0 screen in
headless Chrome at 360 px and fails if any of them scrolls sideways. It needs Chrome or
Chromium (set `CHROME_PATH` to choose one) and fakes the API in the page. Add `--width
320` to check another width, or `--shots <dir>` to save screenshots (ADR 0031).

Checks: `npm run lint`, `npm test`, `npm run typecheck`, `npm run build`,
`npm run check:layout`.

### Everything with Docker

From the repository root, with Docker Desktop running and Ollama running on Windows:

```powershell
docker compose up -d --build --wait
```

This starts the web app (http://localhost:8080), the API (http://localhost:8000), the arq worker,
MongoDB (`localhost:27017`) and Redis (`localhost:6380`). The web container is the production
build served by nginx, which forwards `/api/*` to the API unchanged; for hot reload while
coding, run `npm run dev` in `apps/web` instead (http://localhost:5173).
The API and worker reach Ollama on the host at `host.docker.internal:11434`.
Check them:

```powershell
docker compose exec api python scripts/check_ollama.py
```
```powershell
docker compose exec api python scripts/check_worker.py
```

Stop everything with `docker compose down` (data is kept in Docker volumes).
No native Ollama? Use the containerised one: see the `ollama` profile in `docker-compose.yml`.

## Deploying the demo (§20)

`docs/deploy.md` is the runbook. It covers what runs where, every setting, seeding
from a checkout, and `scripts/smoke_deploy.py <url>`, which checks a deployed demo end
to end without starting a plan.
- Planning is off on the demo by default (`LLM_DAILY_GENERATION_CAP=0`).
- The web image finds the API through `API_UPSTREAM`.

See ADR 0032.

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request (PLAT-07):

| Job | Steps |
| --- | --- |
| `api` | `ruff check .` · `mypy` · `pytest` (unit + integration, against a MongoDB service container) · the evaluation robustness suite (`pytest tests/eval`) |
| `web` | `npm run lint` · `npm run typecheck` · `npm test` · `vite build` |

Run the same checks locally before pushing:

```
cd apps/api; ruff check .; mypy; pytest
cd apps/web; npm run lint; npm run typecheck; npm test
```

To make a failing check block merging (T-007's check): on GitHub, open
**Settings → Rules → Rulesets → New branch ruleset**, target `main`, enable
**Require status checks to pass**, and add the `api` and `web` checks.

## Evaluation dataset (§19)

`eval/cases.yaml` holds the 30 evaluation cases from blueprint §19.2: a trip as a
traveller would enter it, and the outcome it must end in. `app/evaluation/cases.py`
loads and checks the file, and `app/evaluation/outcome.py` holds one check per expected
outcome. ADR 0026 explains the choices.

- **Quality, E01–E18.** These run the configured model on recorded API answers, 3
  times each, in process, without a database (ADR 0027). No baseline has been run
  yet, so no quality numbers exist.
- **Robustness, E19–E30.** These run in CI on every push. Each case goes through the
  real planning graph with a fake model and fake services that fail as the case says:
  Overpass down (with and without a cache), OSRM, Open-Meteo or Frankfurter down, or a
  model that answers badly or times out. Each must end in its expected outcome. The
  test also checks that its fault really happened. A control run of the same trip with
  nothing wrong must not show the result, so a case can't pass without its fault.

Budgets are levels, not prices. Each level is a multiple of the destination's
minimum cost for the stay tier, worked out from its curated cost index the way the
planner does it: tight 1.05×, moderate 1.3×, generous 2×, impossible 0.6×.

```
cd apps/api; pytest tests/eval -v                    # the robustness suite
pytest tests/unit/test_eval_dataset.py               # the dataset matches §19.2
```

A baseline (§19.4) runs from `apps/api`, with the model set as for the worker
(`LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`):

```
.venv/bin/python scripts/run_eval.py --record --gpu "none"   # live services, once
.venv/bin/python scripts/run_eval.py --gpu "none"            # both suites, replayed
.venv/bin/python scripts/eval_report.py                      # docs/eval-report.md
```

`--record` keeps every API answer in `eval/fixtures/`. Later runs replay those
answers, with the clock set to the recording's time, so runs differ only by what the
model does. Results go to `eval/results/<date>-<commit>.json`. The report is
generated from them, compared with the run before, and never edited by hand. Commit
the fixtures, results and report together.

## API types (OpenAPI → TypeScript)

The frontend's API types are generated from the backend, never written by hand (T-008).
After changing a route or a Pydantic model, regenerate and commit both outputs:

```
cd apps/api; .venv\Scripts\python scripts\export_openapi.py   # → packages/contracts/openapi.json
cd apps/web; npm run gen:api                                  # → src/lib/api/generated/
```

Import them as `import type { HealthResponse } from "@/lib/api/generated"`.
CI fails if either file is out of date.
