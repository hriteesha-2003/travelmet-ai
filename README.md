# Travelmet AI

A trip planner that shows its working. You pick a destination, dates, a budget and
what you enjoy, and it plans 1 to 7 days. Every place, opening time, route, forecast
and price in the plan shows where it came from. Anything it couldn't find is marked
"Unavailable", never made up.

How it plans:

- **One AI step.** A single Planner call arranges places that were already researched
  into days. Everything around it is ordinary code: finding places, routing, weather,
  exchange rates and the budget.
- **Checked before you see it.** A deterministic critic checks every day: opening
  hours, travel time, meals and budget. It fixes what it can and asks the Planner to
  redo only the days it can't fix.
- **You decide.** A plan is a proposal until you approve it.

The specification is [docs/blueprint-v1.2.md](docs/blueprint-v1.2.md).
[docs/architecture.md](docs/architecture.md) explains how the pieces fit.

## Run it locally

You need:
- **Git.**
- **Docker** with Compose: Docker Desktop on Windows or macOS, Docker Engine on Linux.
- **[Ollama](https://ollama.com)** running on your machine, with a model pulled. The
  default is `qwen3:4b`. About 8 GB of free memory is enough for a 4-bit 4–8B model
  with the 16K-token window the app asks for (`LLM_CONTEXT_TOKENS`, ADR 0070); a GPU
  or Apple Silicon makes it faster.

```bash
git clone <this repository> travelmet-ai
cd travelmet-ai
ollama pull qwen3:4b
ollama pull nomic-embed-text   # ranks places by meaning (ADR 0072)
docker compose up -d --build --wait
docker compose exec api python scripts/seed_destinations.py
```

Then open **http://localhost:8080**:

1. **Sign up.** A few questions about how you like to travel fill in your trips. You
   can skip them.
2. **Plan a trip.** Kolkata, Jaipur or Singapore have full data, prices included.
   Other places work with map data only. Too little data gets an explanation instead
   of a plan.
3. **Plan the trip.** The planning page shows each stage as it runs. On a CPU, the AI
   step can take a few minutes.
4. **Review the proposal**, then approve it, reject it or ask for changes.
5. **Keep going.** Edit, move or replace stops, plan a day again, restore an earlier
   version, ask the trip assistant, rate stops, and share a read-only link or export
   the plan as a PDF or calendar file.

What's running:

| Service | Where |
| --- | --- |
| Web app (the production build, served by nginx) | http://localhost:8080 |
| API, with interactive docs | http://localhost:8000/docs |
| Planning worker | in the background |
| MongoDB | `localhost:27017` |
| Redis | `localhost:6380` |

The API and worker reach Ollama on your machine at `host.docker.internal:11434`. Check
the connections with:

```bash
docker compose exec api python scripts/check_ollama.py   # the model answers
docker compose exec api python scripts/check_worker.py   # the worker is listening
```

Stop everything with `docker compose down`. Your data stays in Docker volumes; add
`-v` to delete it too.

**No Ollama on your machine?** Run it in a container instead (CPU only):

```bash
LLM_BASE_URL=http://ollama:11434 docker compose --profile ollama up -d --build --wait
docker compose exec ollama ollama pull qwen3:4b
docker compose exec ollama ollama pull nomic-embed-text
```

**Another model:** set `LLM_MODEL` (and `LLM_BASE_URL` if needed) before
`docker compose up`. Every setting is listed, with its default, in
[.env.example](.env.example).

**"Try the demo"** opens a read-only account with recorded trips once they exist (see
[data/demo/README.md](data/demo/README.md)). None are recorded yet, so for now the
demo account is empty.

## Develop

Run MongoDB and Redis in Docker, and the app from source, with hot reload.

```bash
docker compose up -d --wait mongodb redis
```

**API** (Python 3.12+), from `apps/api`:

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"        # Windows: .venv\Scripts\pip ...
.venv/bin/python scripts/seed_destinations.py
.venv/bin/uvicorn app.main:app --reload  # http://localhost:8000
```

**Worker**, in a second terminal from `apps/api`:

```bash
.venv/bin/arq app.workers.settings.WorkerSettings
```

**Web** (Node 22.12+), from `apps/web`:

```bash
npm install
npm run dev                              # http://localhost:5173
```

Vite forwards `/api/*` to the API on port 8000, so the browser sees one origin, as
in production. http://localhost:5173/styleguide shows the design tokens and every
component.

On Windows, replace `.venv/bin/` with `.venv\Scripts\` throughout.

## Tests and checks

CI runs all of these on every push ([.github/workflows/ci.yml](.github/workflows/ci.yml)).
To make a failing check block merging: on GitHub, open **Settings → Rules → Rulesets →
New branch ruleset**, target `main`, turn on **Require status checks to pass**, and
add the three jobs: `api (ruff, mypy, pytest)`, `web (eslint, tsc, vitest)` and
`web image (security headers)`.

| Where | Command | What |
| --- | --- | --- |
| `apps/api` | `.venv/bin/ruff check . && .venv/bin/ruff format --check .` | Lint and format |
| `apps/api` | `.venv/bin/mypy` | Types (strict) |
| `apps/api` | `.venv/bin/pip-audit --skip-editable` | Known advisories in Python packages |
| `apps/api` | `.venv/bin/pytest -m "not integration" --ignore=tests/eval` | Unit tests. No database needed. |
| `apps/api` | `.venv/bin/pytest -m integration` | Against real MongoDB and Redis (`docker compose up -d mongodb redis`) |
| `apps/api` | `.venv/bin/pytest tests/eval` | The robustness evaluation, E19–E30 |
| `apps/web` | `npm run lint && npm run typecheck && npm test` | Lint, types, unit tests, and axe on every main screen |
| `apps/web` | `npm audit --omit=dev && npm audit --audit-level=high` | Known advisories in npm packages |
| `apps/web` | `npm run build && npm run check:layout` | No main screen scrolls sideways at 360 px, squeezes text narrower than a word, or has anything blocked by the CSP (needs Chrome). Add `-- --width 768` or `-- --width 1280` for the other two widths AC-16 names. |
| CI only | build the web image, then `npm run check:headers -- <url>` | nginx sends every security header |

**API types are generated, never written by hand.** After changing a route or a
Pydantic model, regenerate both files, and commit them:

```bash
cd apps/api && .venv/bin/python scripts/export_openapi.py   # packages/contracts/openapi.json
cd apps/web && npm run gen:api                              # src/lib/api/generated/
```

CI fails if either is out of date.

## Documentation

| Read | For |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | How it fits together: services, the planning graph, jobs and progress, data and sources, the web app |
| [docs/adr/](docs/adr/README.md) | Why: one record per decision, and where each of the blueprint's final decisions (§25) is recorded |
| [docs/blueprint-v1.2.md](docs/blueprint-v1.2.md) | The specification: requirements, screens, tasks and acceptance criteria |
| [docs/accessibility.md](docs/accessibility.md) | The accessibility checks and the manual keyboard checklist |
| [docs/security.md](docs/security.md) | What protects the app, where each part is tested, and what to do when an audit fails |
| [docs/performance.md](docs/performance.md) | The landing page's Lighthouse figures, before and after T-411, and how to measure again |
| [docs/deploy.md](docs/deploy.md) | Deploying the public demo, and checking a deployment |
| [docs/assumptions.md](docs/assumptions.md) | Where each of §28's assumptions stands: what was checked, when, and what is left |
| [docs/acceptance.md](docs/acceptance.md) | Each acceptance criterion (§23) and the tests or steps that check it, and the P0 checklist (§27.2) |
| [docs/walkthrough.md](docs/walkthrough.md) | The script for the walkthrough video: one trip in 2 minutes, then what M3 to M5 added |
| [eval/](eval/) and [docs/architecture.md#evaluation](docs/architecture.md#evaluation) | The evaluation cases, and how to run a baseline |

## Repository layout

```text
apps/api/            FastAPI backend and planning worker (router → service → repository)
apps/web/            React + TypeScript + Tailwind web app
packages/contracts/  The OpenAPI spec, and the itinerary fixtures both apps test against
data/destinations/   Curated destination datasets, every number cited
data/demo/           Recorded demo trips
eval/                Evaluation cases, recorded API answers, run results
docs/                Specification, architecture, decision records, guides
spikes/              Throwaway experiments
```
