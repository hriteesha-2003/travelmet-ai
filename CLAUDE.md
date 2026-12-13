# Travelmet AI
Spec: docs/blueprint-v1.2.md (source of truth; cite task and requirement IDs).
Backend: apps/api — FastAPI, router → service → repository; every user-owned query takes user_id.
Frontend: apps/web — React + TS + Tailwind + shadcn/ui; tokens in tailwind config.
Rules: one Planner LLM node; deterministic critic and budget; every factual field is {value, source}; never fabricate data.
Commands: docker compose up · pytest · ruff · mypy · npm test · npm run lint
Done = task's check passes + CI green. Don't add dependencies without asking.
