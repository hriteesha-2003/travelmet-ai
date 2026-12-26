# Deploying the public demo (§20, T-409)

This is the runbook for the portfolio demo described in §20.1. It is not a production
setup. The demo shows seeded trips, and **planning new trips is off by default**, so it
can run on free tiers with no LLM.

Which hosts to use is your choice. §20.1 names Vercel, Netlify or Cloudflare Pages for
the web, Render, Fly.io or Railway for containers, MongoDB Atlas and Upstash. Free
tiers change: check sleeping, hour caps and card requirements before you pick one.

## What runs

| Piece | From | Notes |
| --- | --- | --- |
| Web | `apps/web/Dockerfile` (nginx, port 8080) | Serves the app and forwards `/api/*` and `/health` to the API, so the browser sees one origin: the refresh cookie and the event stream stay same-origin. Set `API_UPSTREAM` to the API's URL. |
| API | `apps/api/Dockerfile` (uvicorn, `$PORT` or 8000) | Creates its MongoDB indexes at start. |
| Worker | the API image, command `arq app.workers.settings.WorkerSettings` | Runs plans. It is only needed when planning is on. With `LLM_DAILY_GENERATION_CAP=0`, no job is ever queued. |
| MongoDB | Atlas, or any MongoDB 7+ | One database (`MONGODB_DB`, default `travelmet`). |
| Redis | Upstash, or any Redis 7+ | Holds rate limits, the job queue and progress pings. Use a `rediss://` URL for TLS. |

**Hosting the web on a static host instead of the web image.** That works only if the
host can proxy `/api/*` to the API on the same origin, *streaming* responses. If it
buffers, the planning page falls back to polling every 3 s, which still works. If the
host can't proxy at all, use the web image.

## Settings

**API and worker** (the same values for both; every name is in `.env.example`):

| Variable | Demo value |
| --- | --- |
| `APP_ENV` | `production`. Startup refuses to run without `JWT_SECRET`. |
| `JWT_SECRET` | 48+ random bytes: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Keep it secret, and the same for every API instance. |
| `MONGODB_URL`, `MONGODB_DB` | From Atlas. Allow the API host's outbound addresses in Atlas's access list. |
| `REDIS_URL` | From Upstash (`rediss://…`). |
| `WEB_ORIGINS` | The public web origin as JSON, e.g. `["https://travelmet.example.com"]`. It is used for CORS and the CSRF check on refresh and logout. In production, startup refuses any origin that isn't https. |
| `COOKIE_SECURE` | `true`. Startup refuses `false` in production. |
| `CONTACT_EMAIL` | The **operator's** contact address, sent in the User-Agent to Photon, Overpass, OSRM and the other public services (DATA-12). Choose it yourself. Set it if planning is on: without a contact, Wikimedia answered 429 after about ten requests in a minute, so most stops lose their description and photo (ADR 0069). |
| `LLM_DAILY_GENERATION_CAP` | `0`: planning off (§20.1). Set a number only with a hosted LLM that has a hard spend cap. Then also set `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL` and `LLM_API_KEY`, and run the worker. |
| `DEMO_LIVE_GENERATION` | `false` (the default). The demo account stays read-only. |

Rate limits keep their defaults (§16.3): 5 plans per user per hour and 60 searches per
user per minute.

**Web image:** `API_UPSTREAM=https://<the API's host>`. Leave it at the default
`http://api:8000` only when both run in one Compose project.

## Release (§20.4)

1. **CI green** on the commit you deploy: lint, types, unit and integration tests,
   the robustness evaluation, the layout check at 360 px, and the axe checks.
2. **Release checklist**, by hand:
   - a local end-to-end run with Ollama;
   - the keyboard pass in `docs/accessibility.md`, with the result recorded there.
3. **Seed** from a checkout of the same commit. The data files live in the repo, not
   in the images. From `apps/api`:

   ```bash
   export MONGODB_URL='mongodb+srv://…' MONGODB_DB=travelmet
   .venv/bin/python scripts/seed_destinations.py   # every dataset: Kolkata, Jaipur and
                                                   #   Singapore curated; Mumbai and
                                                   #   Bangkok Map-only until approved
   .venv/bin/python scripts/seed_demo.py           # the demo account and its recorded trips
   ```

   Both are safe to run again. Both validate everything before writing, and write
   nothing if a file is invalid.
4. **Deploy** the API, the worker (if planning is on) and the web image. Wait for
   `/health` to answer with `"database": "ok"`.
5. **Smoke test** the public URL. From `apps/api`:

   ```bash
   .venv/bin/python scripts/smoke_deploy.py https://travelmet.example.com
   ```

   It checks:
   - the app and a deep link load;
   - health;
   - "Try the demo" signs in;
   - the demo's trips are listed and each plan loads;
   - every value has a source, OpenStreetMap data carries its attribution, and every
     stop has coordinates.

   It never starts a plan. Then check the security headers and that the scripts go
   out compressed. From `apps/web`:

   ```bash
   npm run check:headers -- https://travelmet.example.com
   ```

   A host that adds headers of its own, or sends the scripts uncompressed, can make
   this fail. If it does, see [security.md](security.md#security-headers). To measure
   the deployment's speed, see [performance.md](performance.md#how-to-repeat).
6. **Look at it**, on a phone and on a desktop:
   - Try the demo and open each seeded trip.
   - Map tiles load, and the © OpenStreetMap attribution shows on the map.
   - Source badges open.
   - A trip's plan button isn't offered to the demo.
   - Register a throwaway account and try to plan. It should say "Planning new trips
     is switched off on this server."

**Rolling back:** redeploy the previous image tags. The seeds don't change the
schema, so the old version reads the same data.

## Known gaps

- **No demo trips are recorded yet** (T-131). `data/demo/` holds only its README. The
  recordings must come from real planner runs:
  - run `scripts/record_demo.py` with Ollama, then commit the files;
  - until then, `seed_demo.py` creates an empty demo account, and step 5's "demo trips
    listed" fails.
- Public Overpass, OSRM and Photon are fine for a low-traffic demo only (§20.1).
