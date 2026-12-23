# ADR 0023: Demo mode: a read-only account holding recorded trips

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §15 S1–S4, §16.1 (roles), §20 (demo hosting), DISC-04, UC-05,
  NFR-010, AC-13, D-25; task T-131; ADRs 0003 (tokens), 0013 (checkpoints)

## Context

DISC-04: "one click signs into a read-only demo account with 3 pre-generated trips".
§16.1 puts the role in the token (`user` or `demo`) and says the demo role "is
read-only, enforced in the service layer, and cannot start generations unless live
demo generation is enabled". AC-13: "the demo opens a seeded trip without calling an
LLM". The T-131 check: "Fresh database shows 3 complete trips; demo cannot write".

Two things pull against each other here. The demo must show finished trips, but the
product promises that every fact has a real source and nothing is made up (NFR-010).
A hand-written itinerary labelled as the planner's work would break that promise in
the one place a newcomer is most likely to look.

## Decision

**The account.** One user, `demo@travelmet.invalid`, with role `demo`, made by
`scripts/seed_demo.py`. `.invalid` is reserved (RFC 2606), and the API's email check
refuses it, so nobody can register it or type it into the login form. Its password
is random and is not kept. Password login refuses a `demo` account anyway.
`POST /auth/demo` is the only way in: it issues an ordinary session (access token
with `role: demo`, refresh cookie), or `503 demo_unavailable` before the seed has run.

**Read-only, in the service layer.** `app/modules/auth/permissions.py` has
`ensure_can_write` and `ensure_can_generate`. Creating a trip and reviewing a version
call the first. Starting a generation calls the second, which lets the demo through
only when `DEMO_LIVE_GENERATION` is true (default false). Both raise
`403 demo_read_only`, with a message the page can show as it is. Reads are unchanged.
Every user-owned query is still scoped to the token's user id, the demo's included.

**The trips are recordings of real runs.** `scripts/record_demo.py` plans three
trips through the public API on a running stack, exactly as a user would: sign up,
create, generate, wait, approve. It then saves the trip and its approved version to
`data/demo/<slug>.json`. The trips are Kolkata, Jaipur, and Singapore with a USD
budget, so the demo shows a currency conversion. `seed_demo.py` validates every file
first and writes nothing if any is invalid. A valid file is an approved, generated
version of its own trip, with no extra fields, and no two files may share a
generation. It then replaces the demo's trips with copies that have new ids and the
demo's user id. The recorded jobs are named `recorded:<job id>`, so a copy never
claims another version's generation (the unique index from T-125) when it is seeded
into the database it was recorded in. Every other field is stored as recorded. The
seed is idempotent, and it refuses to touch an ordinary account that holds the demo
address. CI runs `seed_demo.py --check`.

**The web app** reads `role` from the session (`UserPublic.role`, now in the
contract):
- "Try the demo" is on the login page and the home page.
- A banner on every signed-in page says the demo is read-only and links to sign-up.
- The demo doesn't see the controls it can't use: plan a new trip, plan a draft,
  retry planning, approve or reject. `/trips/new` explains instead of showing the
  form.
- The demo session doesn't redirect away from `/login` and `/register`, so signing
  up from the demo simply replaces its session. Signing out first caused a race
  with the protected page's own redirect.

## Consequences

- **Not met yet: "Fresh database shows 3 complete trips".** The recordings need one
  run of `record_demo.py` on a machine with the full stack and an LLM (`docker
  compose up` with Ollama, or a hosted model), then a human read of each file before
  committing it. Until then the demo account exists, signs in and is read-only, but
  has no trips. `seed_demo.py` says how many of the 3 are recorded. Hand-writing them
  was rejected: it would be fabricated provenance (NFR-010). The blueprint's fallback
  ("skip T-131's seeded trips and use the recorded walkthrough", §21) remains open.
- **Recordings age.** Their dates, forecasts and prices are those of the day they
  were recorded, and the trips move to "Past" after their dates. Re-record to
  refresh. The seed never shifts dates, because that would detach the forecasts from
  the days they were made for.
- **Live demo generation shares state.** With `DEMO_LIVE_GENERATION=true`, every
  visitor uses the same account. A new plan of a seeded trip becomes its current
  version, it waits for a review the demo can't give, and it uses the account's one
  generation limit. Re-seeding restores the trips. The web app doesn't know the
  setting, so it hides planning from the demo either way. Showing it when the
  setting is on would need the API to report the setting.
- **The demo's sessions are ordinary sessions** for one shared user: refresh-token
  rotation and reuse detection apply per browser, as for anyone (AUTH-09). Each click
  stores one refresh token, which expires like any other. `POST /auth/demo` has no
  rate limit yet: it should get the login limit when AUTH-08 (P1) adds one. T-412
  adds the hardening tests for the demo role.
