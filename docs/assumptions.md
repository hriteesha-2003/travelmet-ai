# Assumptions checked (§28)

§28 lists 17 assumptions that were "not known to be false" but had not been checked.
This page records where each one stands: what was checked, when and against what, and
what is left. §29 says the blueprint's rating can't rise until these are checked and the
baseline is measured.

**On 2026-12-26:** 13 of the 17 hold, 4 of them after a change to the code or the docs.
A-09 fails on the build machine, A-16 needs a model, and 2 are the owner's (A-12, A-17).

| Status | Meaning |
| --- | --- |
| Holds | Checked against the provider's current pages, or run. Nothing had to change. |
| Holds, after a change | Checked. The code or the docs changed to fit what was found. |
| Fails | Checked, and it does not hold here. What follows from that is recorded. |
| Needs a model | Can only be checked with Ollama or a hosted model. |
| Owner | For the owner to check or decide. |

| # | Assumption | Status | Checked |
| --- | --- | --- | --- |
| [A-01](#a-01-photon-for-autocomplete) | Public Photon is fine for autocomplete | Holds | 2026-12-13 |
| [A-02](#a-02-one-batched-overpass-query-per-destination) | Public Overpass tolerates one cached query per destination | Holds | 2026-12-16 |
| [A-03](#a-03-the-osrm-demo-server) | The OSRM demo server is usable, and which profiles it serves | Holds | 2026-12-16 |
| [A-04](#a-04-open-meteo) | Open-Meteo's horizon, archive, terms and attribution | Holds, after a change | 2026-12-26 |
| [A-05](#a-05-frankfurter) | Frankfurter has the launch currencies, and how often it updates | Holds | 2026-12-26 |
| [A-06](#a-06-wikipedia-wikidata-and-commons) | Wikipedia and Commons give the fields needed; hotlinking | Holds, after a change | 2026-12-26 |
| [A-07](#a-07-langgraph) | LangGraph's interrupt, resume, streaming and checkpointer APIs | Holds | 2026-12-22, 2026-12-26 |
| [A-08](#a-08-and-a-09-the-local-model) | Ollama's schema-constrained output works with the model | Holds, after a change | 2026-12-26 |
| [A-09](#a-08-and-a-09-the-local-model) | The machine runs a 7–8B model fast enough | Fails | 2026-12-26 |
| [A-10](#a-10-arq) | arq is maintained and works with current Python and Redis | Holds | 2026-12-12, 2026-12-26 |
| [A-11](#a-11-the-async-mongodb-driver) | Which async MongoDB driver to use | Holds | 2026-12-26 |
| [A-12](#a-12-a-hosted-model) | A hosted provider's pricing, retention and spend caps | Owner | before enabling one |
| [A-13](#a-13-free-hosting-tiers) | Free-tier limits and card requirements of the hosts | Holds, after a change | 2026-12-26 |
| [A-14](#a-14-owasp-on-passwords-and-jwt) | OWASP's argon2id parameters and JWT guidance | Holds | 2026-12-26 |
| [A-15](#a-15-the-launch-destinations) | Kolkata, Jaipur and Singapore pass the coverage audit | Holds | T-116 |
| [A-16](#a-16-starting-thresholds) | The starting thresholds | Needs a model | not yet |
| [A-17](#a-17-task-size-estimates) | Task size estimates | Owner | not yet |

## A-01 Photon for autocomplete

**Holds**, for development and a low-traffic demo.

- Read on 2026-12-13 ([ADR 0004](adr/0004-geocoding-photon-and-offline-time-zones.md)):
  the public instance asks for fair use, throttles heavy users and promises nothing.
  Its README says it suits "very occasional searches". It gives no number.
- The app caches answers for 30 days, sends at most one request a second per process,
  and waits for a pause in typing before it searches.
- **Left:** real traffic needs a Photon of your own (`PHOTON_BASE_URL`). No code change.

## A-02 One batched Overpass query per destination

**Holds**, for development and a low-traffic demo.

- Read on 2026-12-16 ([ADR 0006](adr/0006-places-overpass-batched-query.md)):
  overpass-api.de states about 10,000 requests and 1 GB a day per user. Its listing on
  the OSM wiki "strongly" discourages apps that only read OSM data. During development
  it was at capacity for minutes at a time.
- The app sends one query per destination and caches the answer.
- **Left:** real traffic needs another instance (`OVERPASS_URL`).

## A-03 The OSRM demo server

**Holds**, for car routes only.

- Tested on 2026-12-16 ([ADR 0007](adr/0007-routing-osrm-and-straight-line-fallback.md)):
  the demo server answers every profile (`driving`, `foot`, `walking`, `bike`) with the
  same car route.
- So the app asks for driving only. Walking and transit times are derived and labelled
  (D-11). When OSRM fails, the map draws a dashed straight line marked "approximate"
  (D-23).
- **Left:** nothing for the demo. Self-hosted routing with timetables is in §26.

## A-04 Open-Meteo

**Holds, after a change.**

- Re-read on 2026-12-26: the terms, the licence page, and the forecast and historical
  API docs. The first reading is in
  [ADR 0008](adr/0008-weather-open-meteo-forecast-and-10-year-average.md).
- `forecast_days` is 0–16, default 7. The archive goes back to 1940, and ERA5 data
  arrives with a 5-day delay. The app shows the forecast within 16 days, and beyond that
  the average of the same dates over the previous 10 years.
- The free API is for non-commercial use only. Its limits are under 10,000 calls a day,
  5,000 an hour, 600 a minute and 300,000 a month. They are counted per IP address, and
  the terms warn that Vercel, Netlify and Render may hit them sooner.
- The data is CC BY 4.0: "You must include a link next to any location Open-Meteo data
  are displayed." The app credited it only on its About page. **Changed:** every day's
  weather now links "Weather data by Open-Meteo.com"
  ([WeatherStrip.tsx](../apps/web/src/features/itinerary/WeatherStrip.tsx)).
- **Left:** the terms call sites with subscriptions or ads commercial, and
  "promotional activities" too. They don't mention portfolio demos. Decide before
  turning planning on in public. Open-Meteo is called only by planning jobs and the
  assistant, and the demo's `LLM_DAILY_GENERATION_CAP=0` turns both off.

## A-05 Frankfurter

**Holds.**

- Checked on 2026-12-26 against `api.frankfurter.dev/v1`, the app's base URL. Its
  currency list has 30 currencies, including INR, SGD and THB (Bangkok's).
- Rates are dated working days only. On Saturday 26 December the latest was Thursday
  24 December. A range from 14 to 24 December returned 9 dates, none of them a weekend.
- VND, LKR and NPR are not in the list. A destination priced in one of them keeps its
  costs in its own currency and shows conversion as unavailable (`currency_unsupported`,
  E23).
- **Left:** nothing. The coverage audit checks each new destination's currency, and
  fails if Frankfurter has no rate for it (§8.8).

## A-06 Wikipedia, Wikidata and Commons

**Holds, after a change.** The full account is
[ADR 0069](adr/0069-wikimedia-rate-limits.md).

- Run on 2026-12-26: the app's own adapter, against the live APIs, on launch-city
  places. Indian Museum (Kolkata) and Hawa Mahal (Jaipur) each got a Wikipedia excerpt
  and a Commons photo under an allowed licence, with its author. The photo was served
  from upload.wikimedia.org. Every field the adapter reads was there.
- From the twelfth request in a few seconds, Wikimedia refused (429). Its 2026 limits
  allow 10 requests a minute for an unidentified client and 200 with a User-Agent that
  carries contact details. **Changed:** at most 200 requests a minute, no retry after a
  429 and a minute's pause instead, and no caching of an answer that lost a part.
- Hotlinking: none of the pages read (the User-Agent policy, API etiquette, the robot
  policy and the rate limits) says anything about showing upload.wikimedia.org images
  on another site. Their media rules ask for thumbnails over originals, and the app
  shows 640 px thumbnails.
- **Left:** set `CONTACT_EMAIL` before turning planning on ([deploy.md](deploy.md)).
  Wikimedia says the 2026 limits may change.

## A-07 LangGraph

**Holds.**

- Built and tested at M1b ([ADR 0013](adr/0013-planning-graph-and-checkpoints.md)). The
  review step is a LangGraph interrupt. The review endpoint queues a job that resumes it
  with `Command(resume=…)` on the same thread. Progress comes from the graph's `updates`
  stream, one event per finished node (D-18), so custom stream events weren't needed.
- No published MongoDB checkpointer fitted, so `app/planning/checkpointer.py`
  implements `BaseCheckpointSaver`. An integration test checks that it answers exactly as
  LangGraph's `InMemorySaver` does.
- The pins are `langgraph>=1.3.5,<1.4` and `langgraph-checkpoint>=4.4.1,<4.5`. On
  2026-12-26 PyPI's latest were 1.3.6 and 4.4.2, both released on 2026-12-22, inside
  the pins.
- **Left:** read the release notes before widening a pin (risk K8).

## A-08 and A-09 The local model

Run on 2026-12-26 on the build machine: an Intel Core i5-8350U (4 cores, 8 threads),
16 GB of memory and no usable GPU, with Ollama and qwen3:4b (Q4_K_M). A 7–8B model
doesn't fit beside the stack in 16 GB, so the 4B model was used.

**A-08 holds, after a change.**

- `scripts/check_ollama.py` (T-002) got a schema-constrained answer through the app's
  own provider adapter in 8.9 s.
- The Planner's own schema came back valid in the first full plans: the Kolkata demo
  trip and quality case E01.
- The change: Ollama's default window with no GPU is 4,096 tokens, and it cut 4,445-
  and 6,258-token Planner prompts without an error. The adapter now asks for 16,384
  (`LLM_CONTEXT_TOKENS`, [ADR 0070](adr/0070-ollama-context-window.md)).

**A-09 fails on this machine.** "Fast enough" means a Planner call under the 300 s
`LLM_TIMEOUT_S` default.

- Prompts are read at about 23–32 tokens a second, and the reply is written at about
  2.3–2.6 tokens a second.
- A 3-day Kolkata plan took 8 min 30 s: 4,444 prompt tokens in 194 s, then 728 reply
  tokens in 323 s. A Jaipur plan took 7 min.
- With a 16K window and an 8-bit cache (`OLLAMA_KV_CACHE_TYPE=q8_0`), the model server
  used about 3.8 GB.
- What follows: on a machine like this, set `LLM_TIMEOUT_S=1800` and
  `JOB_TIMEOUT_S=3600`. The evaluation runs were made that way, 1 run a case. Use a
  GPU, or a hosted model, for anything faster.
- **Left:** the planning latency the baseline records, p50 and p95, for the whole plan
  and each node, from the M2 baseline and the final run (T-402, T-414).

## A-10 arq

**Holds.**

- Checked on 2026-12-12 ([ADR 0001](adr/0001-job-queue-arq.md)): arq is in maintenance
  mode. 0.28.0 worked with redis-py 5.3.1 against Redis 8.12. The queue sits behind a
  thin wrapper.
- Re-checked on PyPI on 2026-12-26: 0.28.0, released on 2026-04-16, is still the
  latest. It lists Python up to 3.14, and the API image runs 3.13.
- **Left:** if arq stops working on a new Python or Redis, the wrapper is the one
  place to change (risk K9).

## A-11 The async MongoDB driver

**Holds.**

- The app uses PyMongo's own async API (`AsyncMongoClient`, `pymongo>=4.20,<5`), not
  Motor.
- On 2026-12-26 PyMongo's latest was 4.20.3 (2026-12-10). Motor's own PyPI page says
  "Motor will be deprecated on May 14th, 2026, one year after the production release of
  the PyMongo Async driver", and recommends moving to it.

## A-12 A hosted model

**Owner**, before enabling one.

- The default provider is local Ollama (`LLM_PROVIDER=ollama`). The demo deployment sets
  `LLM_DAILY_GENERATION_CAP=0`, which refuses every plan and every assistant question.
- **Left:** before setting a cap above 0, read the provider's pricing, model
  availability, data-retention terms and spend-cap settings. Set a hard spend cap at the
  provider, as [deploy.md](deploy.md) says. The payloads already exclude personal data
  (D-15).

## A-13 Free hosting tiers

**Holds, after a change.** [deploy.md](deploy.md#free-tiers) now lists what each plan
page said on 2026-12-26, and what follows for this app:

- Render's free instances spin down after 15 minutes idle and take about a minute to
  wake. A background worker can't run on them.
- With a worker running, Upstash's free 500,000 commands a month last under 3 days. arq
  checks the queue every 0.5 s, and the worker records its health every 10 s: about
  190,000 commands a day.
- Atlas pauses a free cluster after 30 days with no connections.
- Fly.io without a card gives $1 of credit for 7 days.
- With planning off, the demo needs no worker. It fits the free tiers of Render, Railway,
  Atlas and Upstash. Fly.io needs a card.
- **Left:** the owner picks the hosts, and re-reads their plan pages before signing up.

## A-14 OWASP on passwords and JWT

**Holds.** Both cheat sheets were re-read on 2026-12-26, as ADRs
[0002](adr/0002-password-hashing-argon2id.md) and
[0003](adr/0003-sessions-jwt-and-rotating-refresh-tokens.md) asked before release.

- Password Storage: argon2id with at least 19 MiB, 2 iterations and 1 lane, or an
  equivalent from 7 MiB with 5 iterations up to 46 MiB with 1. The app uses 64 MiB, 3
  iterations and 4 lanes, above every minimum.
- JWT: reject `none` and hard-code the accepted algorithms. An HMAC secret needs at least
  160 bits of entropy and at least the hash's size, from a secure generator, never a
  password. The app accepts HS256 only, requires a 32-byte key, and
  [deploy.md](deploy.md) generates 48 random bytes.
- The JWT sheet now prefers server-side sessions for traditional web apps, because
  stateless tokens are hard to revoke. §16.1 keeps access tokens to 15 minutes and
  revokes refresh tokens on the server, so a stolen access token works for at most 15
  minutes. ADR 0003 accepts that.
- The sheet's old "for Java" address now redirects to the general JWT sheet.
- RFC 8725's revision (draft-ietf-oauth-rfc8725bis-10) is in the RFC Editor's queue,
  not yet published.
- **Left:** read the revision when it is published.

## A-15 The launch destinations

**Holds.**

- Kolkata, Jaipur and Singapore passed the coverage audit at T-116
  ([ADR 0010](adr/0010-curated-datasets-and-coverage-audit.md)). The reports are in
  [coverage/](coverage/).
- Mumbai and Bangkok passed it at T-413
  ([ADR 0067](adr/0067-mumbai-and-bangkok-through-the-audit.md)). They stay Map-only
  until the owner approves them.

## A-16 Starting thresholds

**Needs a model.**

- The critic limits, coverage minimums, the 4.5 km/h walking speed, the 1.5 transit and
  1.3 straight-line factors, cache TTLs and timeouts are all set. ADRs
  [0007](adr/0007-routing-osrm-and-straight-line-fallback.md) and
  [0009](adr/0009-coverage-tiers-checked-on-selection.md) mark them as starting values.
- §28 says to tune them from the baseline results. The baseline (T-402) needs a model.

## A-17 Task size estimates

**Owner.**

- §28 asks to compare actual hours with the S/M/L estimates. The repository records
  commits, not hours worked, so only the developer's own log can answer this.
