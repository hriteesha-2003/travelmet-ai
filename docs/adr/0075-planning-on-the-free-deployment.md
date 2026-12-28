# ADR 0075: Planning on the free deployment, with Gemini and the worker in the API container

- Status: accepted
- Date: 2026-12-28
- Changes: §20.1's demo default (planning off), for the owner's Render deployment
- Related: PLAN-12, PLAT-06, §16.3; ADR 0032 (deploying the demo), ADR 0074

## Context

The owner wants visitors to plan trips on the deployed site. Render's free plan runs web
services only, with no background workers, and no model fits in its 512 MB.

## Decision

- **The worker beside the API**: the API image starts with `scripts/start.sh`, which also
  runs the arq worker when `RUN_WORKER=true`, restarting it if it exits. Compose keeps
  its separate worker service (RUN_WORKER unset).
- **The model**: Google Gemini (`gemini-3.5-flash`) through its OpenAI-compatible endpoint
  (`LLM_PROVIDER=openai_compatible`), chosen by the owner, with `LLM_SEND_SEED=false`: Gemini rejects `seed`. The key is set in Render's
  dashboard only. Embeddings use `gemini-embedding-001`; if they fail, ranking falls back.
- **Caps**: `LLM_DAILY_GENERATION_CAP=20` plans a day across users, on top of 5 a user an
  hour (§16.3). The demo account stays read-only.

## Consequences

- The worker sleeps with the API after 15 idle minutes, so its Redis polling stops too.
- One container does both: a long plan shares the API's 512 MB and CPU.
- Gemini's free tier has its own limits and terms; the daily cap keeps use under them.
