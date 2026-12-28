# Deploying the public demo (§20, T-409)

This is the runbook for the portfolio demo described in §20.1. It is not a production
setup. The demo shows seeded trips, and **planning new trips is off by default**, so it
can run on free tiers with no LLM.

Which hosts to use is your choice. §20.1 names Vercel, Netlify or Cloudflare Pages for
the web, Render, Fly.io or Railway for containers, MongoDB Atlas and Upstash. Free
tiers change: check sleeping, hour caps and card requirements before you pick one.
What they said on 2026-12-26 is under [Free tiers](#free-tiers).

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

## Free tiers

What each plan page said on 2026-12-26. Plans change, so read them again before you sign
up ([A-13](assumptions.md#a-13-free-hosting-tiers)).

| Host | The free plan | For this app |
| --- | --- | --- |
| Render | Web services spin down after 15 minutes without traffic, and take about a minute to wake. 750 free instance hours a month per workspace, 512 MB of memory. Only static sites, web services, Postgres and Key Value can use free instances. | The web image and the API run free. The first visit after a quiet spell waits about a minute. A worker can't run free. |
| Railway | $5 of usage a month, up to 1 vCPU and 0.5 GB per service, 1 project, 3 services, no custom domains. Services sleep after 5 to 10 minutes without outbound traffic. No card. | The web, the API and a worker fit in 3 services. A worker that polls Redis keeps itself awake and spends the credit. |
| Fly.io | Without a card: $1 of credit for 7 days, and each Machine stops after 5 minutes of running. With a card: $5 of usage a month. | Needs a card for a demo that stays up. |
| MongoDB Atlas | The Free cluster (formerly M0): 512 MB, 100 operations a second, 500 connections, 10 GB in and 10 GB out a week. Paused after 30 days with no connections. | Enough for the seeded demo. After a month with no visits, resume the cluster. |
| Upstash Redis | 250 MB, 500,000 commands and 10 GB a month, one database. The page doesn't say what happens at the limit. | Enough with planning off. Not enough with a worker running (below). |
| Vercel, Netlify, Cloudflare Pages | Vercel's Hobby plan includes rewrites and a reverse proxy. Netlify's Free plan has a 300-credit limit. Cloudflare Pages takes up to 100 header rules. None of the three pricing pages says whether a free site can proxy `/api/*` to another host, streaming. | Only if the host can proxy (above). The web image needs none of this. |

**With planning on**, the free tiers stop fitting in three places:

- The worker can't run on Render's free plan.
- arq checks the queue every 0.5 s, and the worker records its health every 10 s. That
  is about 190,000 Redis commands a day with no plan running, so Upstash's 500,000 a
  month last under 3 days. Use a Redis plan without that cap.
- Open-Meteo counts its free limits per IP address, and says shared hosts (Vercel,
  Netlify, Render) may reach them sooner. Its free API is also for non-commercial use
  only ([A-04](assumptions.md#a-04-open-meteo)).

## Render

[`render.yaml`](../render.yaml) is a Blueprint for Render, Atlas and Upstash, all on free
plans, with planning off. Render deploys from the GitHub repository, so the commit must be
pushed first.

1. **Atlas:** create a free cluster and a database user. Under Network Access, allow
   `0.0.0.0/0`: Render's free services have no fixed outbound address. Copy the
   `mongodb+srv://…` connection string.
2. **Upstash:** create a Redis database in a region near Singapore. Copy its `rediss://…` URL.
3. **Render:** New → Blueprint, pick this repository. Render reads `render.yaml` and
   asks for the values it marks `sync: false`:
   - `MONGODB_URL` and `REDIS_URL` from steps 1 and 2;
   - `WEB_ORIGINS`: `["https://travelmet-web.onrender.com"]` (the web service's URL);
   - `API_UPSTREAM`: `https://travelmet-api.onrender.com` (the API service's URL);
   - `CONTACT_EMAIL`: your own operator address.

   If Render gave a service another name or URL, use the URLs its dashboard shows.
4. **Seed** Atlas from a checkout of the same commit (Release, step 3 below).
5. **Smoke test** `https://travelmet-web.onrender.com` (Release, step 5 below).

Free services sleep after 15 minutes without traffic: the first visit after that waits
about a minute while both wake.

**Planning** (ADR 0075): the Blueprint runs the worker inside the API's container
(`RUN_WORKER=true`) and plans with Google Gemini. Create a key in Google AI Studio and set
`LLM_API_KEY` on travelmet-api (Environment). Check the key first, from `apps/api`:

```bash
read -rs LLM_API_KEY && export LLM_API_KEY LLM_PROVIDER=openai_compatible \
  LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai LLM_MODEL=gemini-3.5-flash LLM_SEND_SEED=false LLM_SCHEMA_CONSTRAINTS=false
.venv/bin/python scripts/check_ollama.py   # the provider check; any LLM_PROVIDER
```

Set `LLM_DAILY_GENERATION_CAP=0` to switch planning off again.

**Places** (ADR 0077): public Overpass servers refuse Render's address, so fill the
places cache from your own machine after seeding, and again every 60 days:

```bash
.venv/bin/python scripts/seed_places.py   # MONGODB_URL and MONGODB_DB as for the seeding
```

A city that is not in the cache asks Overpass from Render, and planning it fails with
"places unavailable" while Overpass refuses that address.

**Web prices** (ADR 0078): set `TAVILY_API_KEY` on travelmet-api (Environment) to estimate
costs for cities with no price index. Without it those cities show no prices.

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
   the robustness evaluation, the layout check at 360, 768 and 1280 px, and the axe checks.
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
