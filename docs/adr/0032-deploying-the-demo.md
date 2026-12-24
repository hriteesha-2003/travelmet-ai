# ADR 0032: Preparing the public demo deployment

- Status: accepted (the deploy itself is still to do)
- Date: 2026-12-24
- Related: blueprint §20 (environments, configuration, release process), §16.3, K11;
  task T-409; ADR 0023 (demo mode), ADR 0031 (layout check)

## Context

T-409 asks to deploy the web, API, worker, database and Redis, seed them, and keep
demo live generation off by default. Its check is "Public URL works end to end".

Two things are missing before a deploy can happen:

- **Accounts.** §20.1 leaves the hosts open, with "verify" on every free tier. Making
  accounts, paying or entering a card, and publishing a URL are the owner's to do.
- **The repository's own pieces:**
  - `LLM_DAILY_GENERATION_CAP` (§20.3) did not exist;
  - the web image's nginx could reach the API only as the Compose service `api:8000`;
  - the API image ignored a host's `$PORT`;
  - nothing checked a deployed demo (§20.4 step 4).

## Decision

1. **`LLM_DAILY_GENERATION_CAP`**, the server's cap on plans in any 24 hours, across
   every user. It is a sliding window in Redis with the T-119 limiter.
   - **Unset:** no cap (local development).
   - **`0`:** planning off, `503 generation_off` "Planning new trips is switched off
     on this server". That is §20.1's "live generation off" for every account, not only
     the demo, and it is the documented demo value.
   - **`N`:** past it, `429 rate_limited` with `Retry-After` ("… daily planning limit
     is reached. You can plan again in 22 hours.").
   - The hourly per-user slot is taken first. Both slots are given back if anything
     later refuses the job.
   - `DEMO_LIVE_GENERATION` still governs the demo account alone (ADR 0023).
2. **The web image takes `API_UPSTREAM`.** `nginx.conf` became `nginx.conf.template`.
   - The nginx image fills it in at start, defaulting to `http://api:8000`, so Compose
     is unchanged.
   - It sends the upstream's own `Host` (hosted APIs are routed by it), with SNI for
     HTTPS, and passes the browser's host in `X-Forwarded-Host`.
   - The browser still sees one origin, so the refresh cookie and the event stream stay
     same-origin.
3. **The API image listens on `$PORT`** when the host sets one, and otherwise on 8000.
   Its health check follows the same port.
4. **Seeding runs from a checkout** against the target database. The data files are in
   the repo, not the images, as before. The two seed scripts are already idempotent
   and validate before writing, so no wrapper was added.
5. **`scripts/smoke_deploy.py <url>`** checks a deployed demo:
   - the app and a deep link;
   - health with the database up;
   - demo sign-in;
   - the demo's trips and plans;
   - §3's rules on each plan: every value sourced, OpenStreetMap attributed, stops
     placed.

   It is read-only apart from the demo sign-in, and never starts a plan. Unit tests
   run it against a fake deployment.
6. **`docs/deploy.md`** is provider-neutral. It covers what runs, every setting, the
   release steps of §20.4, rollback, and the known gaps.

## Consequences

- The repository is ready to deploy. **T-409's check is not met** until someone with
  the accounts deploys and `smoke_deploy.py` passes against the public URL.
- Neither the Dockerfiles nor nginx could be built or run here: there is no Docker or
  nginx on this machine, and CI doesn't build images.
  - The template substitution was checked with `envsubst`, and the health-check
    command with `sh`.
  - Before deploying, run a `docker compose up --build` to try both images.
- The demo has no recorded trips yet (T-131). Until `record_demo.py` is run against a
  real model, a deployed demo signs in to an empty account, and the smoke test says
  so.
- With planning off, the worker needn't run. With a hosted LLM and a cap, it must.
