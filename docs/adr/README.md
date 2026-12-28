# Architecture decision records

One record per decision that shapes the code: the context, what was decided, and what
follows from it. Records are not edited after the fact. A later decision gets its own
record, which names the one it changes.

To add one, copy the shape of the latest, number it next, and list it here:
- Status, Date, Related (blueprint sections and tasks);
- Context, Decision, Consequences.

| # | Decision |
| --- | --- |
| [0001](0001-job-queue-arq.md) | Use arq for the background job queue |
| [0002](0002-password-hashing-argon2id.md) | Password hashing with argon2id (argon2-cffi) |
| [0003](0003-sessions-jwt-and-rotating-refresh-tokens.md) | Sessions: short JWT access tokens plus rotating refresh-token families |
| [0004](0004-geocoding-photon-and-offline-time-zones.md) | Geocoding with Photon, offline time zones, shared adapter plumbing |
| [0005](0005-trip-model-choices-and-dates.md) | Trip model, form choices and date rules |
| [0006](0006-places-overpass-batched-query.md) | Places from Overpass, one batched query per destination |
| [0007](0007-routing-osrm-and-straight-line-fallback.md) | Routes from OSRM, with a labelled straight-line fallback |
| [0008](0008-weather-open-meteo-forecast-and-10-year-average.md) | Weather from Open-Meteo: forecast, 10-year average, or unavailable |
| [0009](0009-coverage-tiers-checked-on-selection.md) | Coverage tiers, checked when a place is picked |
| [0010](0010-curated-datasets-and-coverage-audit.md) | Curated datasets with cited values, and the coverage audit |
| [0011](0011-generation-jobs-and-limits.md) | Generation jobs: one active per trip, lost jobs, rate limit |
| [0012](0012-job-events-and-sse.md) | Job events: a MongoDB log, a Redis doorbell, an SSE stream |
| [0013](0013-planning-graph-and-checkpoints.md) | The planning graph, its first nodes, and our own MongoDB checkpointer |
| [0014](0014-planner-request-privacy-and-unknown-ids.md) | The Planner's request, notes scrubbing, and rejecting unknown ids |
| [0015](0015-critic-auto-fix-and-revisions.md) | The deterministic critic, auto-fix and revision routing |
| [0016](0016-save-version-and-idempotent-versions.md) | Saving the itinerary version, once per job |
| [0017](0017-human-review-interrupt-and-resume.md) | Human review as a graph interrupt, resumed by a review job |
| [0018](0018-planning-screen-follows-job-events.md) | The planning screen follows the job's events |
| [0019](0019-itinerary-workspace.md) | The itinerary workspace and its source badges |
| [0020](0020-map-panel.md) | The map panel |
| [0021](0021-budget-view.md) | The Budget view, and totals that are the sum of their lines |
| [0022](0022-honest-data-components.md) | Honest-data components in the design system |
| [0023](0023-demo-mode.md) | Demo mode: a read-only account holding recorded trips |
| [0024](0024-minimal-landing-page.md) | The minimal landing page and its hand-off to Create Trip |
| [0025](0025-security-tests-m1.md) | M1 security tests, a route inventory, and CORS for the web origins |
| [0026](0026-evaluation-dataset.md) | The evaluation dataset, its expected outcomes, and the robustness suite in CI |
| [0027](0027-evaluation-runner-and-report.md) | The evaluation runner, recorded API answers, and the report |
| [0028](0028-llm-metrics-per-job.md) | LLM call metrics per job and per evaluation run |
| [0029](0029-autocomplete-rate-limit.md) | The autocomplete rate limit |
| [0030](0030-accessibility-checks.md) | Accessibility checks and fixes on the P0 screens |
| [0031](0031-layout-check-at-360px.md) | Checking the P0 screens at 360 px in headless Chrome |
| [0032](0032-deploying-the-demo.md) | Preparing the public demo deployment |
| [0033](0033-every-fact-has-a-source.md) | Every factual value is {value, source} |
| [0034](0034-one-llm-provider-interface.md) | One LLM provider interface, chosen by configuration |
| [0035](0035-ownership-in-every-query.md) | Ownership in every repository query; 404 for others' resources |
| [0036](0036-descriptions-and-images.md) | Place descriptions and images from Wikidata, Wikipedia and Commons |
| [0037](0037-memory-and-personalisation.md) | Memory: explicit preferences first, learned signals later and reviewable |
| [0038](0038-trip-assistant.md) | The trip assistant: a separate graph that proposes, never writes |
| [0039](0039-security-hardening.md) | Security hardening: headers, log scrubbing, audits, demo writes |
| [0040](0040-saved-preferences.md) | Saved preferences |
| [0041](0041-onboarding-and-prefill.md) | Onboarding, and new trips that start from saved preferences |
| [0042](0042-account-passwords-and-deletion.md) | Profile, passwords, and deleting an account |
| [0043](0043-version-rules-for-changes.md) | How changes to a plan become versions |
| [0044](0044-editing-stops-and-recosting.md) | Editing a stop, and working the budget out again in code |
| [0045](0045-reordering-stops.md) | Reordering stops within and across days |
| [0046](0046-replacing-a-stop.md) | Replacing a stop with a nearby candidate |
| [0047](0047-regenerating-one-day.md) | Regenerating one day, keeping pins |
| [0048](0048-whole-trip-modifiers.md) | Whole-trip modifiers |
| [0049](0049-descriptions-and-photos.md) | Descriptions and photos |
| [0050](0050-cancelling-a-job.md) | Cancelling a job |
| [0051](0051-version-history-and-restore.md) | Version history and restore |
| [0052](0052-editing-and-deleting-a-trip.md) | Editing and deleting a trip |
| [0053](0053-request-changes.md) | Request changes |
| [0054](0054-own-cost-estimates.md) | The traveller's own cost estimates for Map-only places |
| [0055](0055-long-trips-behind-an-evaluation-gate.md) | 8–14 day trips behind an evaluation gate |
| [0056](0056-assistant-conversations.md) | Assistant conversations |
| [0057](0057-assistant-graph-and-read-only-tools.md) | The assistant's graph and read-only tools |
| [0058](0058-asking-the-assistant.md) | Asking the assistant: a job, streamed events and the chat limit |
| [0059](0059-assistant-change-proposals.md) | Change proposals and Apply |
| [0060](0060-assistant-panel.md) | The assistant panel (S10) |
| [0061](0061-feedback.md) | Ratings (thumbs and reasons) |
| [0062](0062-learned-signals.md) | Learned signals in research scoring |
| [0063](0063-what-we-have-learned.md) | "What we've learned" and clearing it |
| [0064](0064-motion-pass.md) | The motion pass |
| [0065](0065-share-links-and-exports.md) | Share links and exports |
| [0066](0066-landing-page-photos-and-first-load.md) | The full landing page, its photos and the first load |
| [0067](0067-mumbai-and-bangkok-through-the-audit.md) | Mumbai and Bangkok, added through the audit |
| [0068](0068-final-evaluation-against-the-m2-code.md) | The final evaluation, compared with the M2 code |
| [0069](0069-wikimedia-rate-limits.md) | Staying within Wikimedia's rate limits |
| [0070](0070-ollama-context-window.md) | Asking Ollama for a context window that holds the Planner's prompt |
| [0071](0071-vibrant-gradient-design.md) | The vibrant-gradient look |
| [0072](0072-semantic-place-ranking.md) | Ranking places by meaning, with embeddings kept in MongoDB |
| [0073](0073-live-landing-destinations.md) | The landing page's cities, live from the API |
| [0074](0074-geocoding-fallback.md) | Open-Meteo's geocoding when Photon fails |
| [0075](0075-planning-on-the-free-deployment.md) | Planning on the free deployment, with Gemini and the worker in the API container |
| [0076](0076-overpass-mirror.md) | An Overpass mirror when the first server fails |
| [0077](0077-seeded-places-cache.md) | Seeding the places cache for the curated destinations |
| [0078](0078-web-prices.md) | Web prices for destinations with no price index |
| [0079](0079-well-known-places-first.md) | Well-known places first, doubtful ones last |

## The final decisions of §25

The blueprint's §25 lists 27 final decisions. The records above are organised by
task, so this table shows where each decision is recorded.

| Decision | Topic | Recorded in |
| --- | --- | --- |
| D-01 | Planner: one LLM node, at most 6 calls | [0013](0013-planning-graph-and-checkpoints.md), [0014](0014-planner-request-privacy-and-unknown-ids.md), [0015](0015-critic-auto-fix-and-revisions.md) |
| D-02 | Critic: deterministic checks with auto-fix | [0015](0015-critic-auto-fix-and-revisions.md) |
| D-03 | Revision: auto-fix, re-plan affected days, then `needs_review` | [0015](0015-critic-auto-fix-and-revisions.md) |
| D-04 | Human approval as a graph interrupt | [0017](0017-human-review-interrupt-and-resume.md) |
| D-05 | Every plan is saved; Approve marks the final one | [0016](0016-save-version-and-idempotent-versions.md), [0017](0017-human-review-interrupt-and-resume.md) |
| D-06 | A new version per generation (edits and restore are not built yet) | [0016](0016-save-version-and-idempotent-versions.md) |
| D-07 | Budget in Python on integer minor units | [0016](0016-save-version-and-idempotent-versions.md), [0021](0021-budget-view.md) |
| D-08 | Every factual field is `{value, source}` | [0033](0033-every-fact-has-a-source.md) |
| D-09 | Curated prices for 3 destinations; web estimates elsewhere ([0078](0078-web-prices.md)) | [0009](0009-coverage-tiers-checked-on-selection.md), [0010](0010-curated-datasets-and-coverage-audit.md) |
| D-10 | Descriptions and images from Wikidata, Wikipedia and Commons (P1) | [0036](0036-descriptions-and-images.md) |
| D-11 | Routes from OSRM, labelled fallbacks | [0007](0007-routing-osrm-and-straight-line-fallback.md) |
| D-12 | Weather: forecast, same-dates average, or unavailable | [0008](0008-weather-open-meteo-forecast-and-10-year-average.md) |
| D-13 | Currency: the Frankfurter rate and its date, stored on the version | [0005](0005-trip-model-choices-and-dates.md), [0016](0016-save-version-and-idempotent-versions.md) |
| D-14 | One LLM interface; Ollama by default | [0034](0034-one-llm-provider-interface.md) |
| D-15 | LLM privacy: a field allowlist, notes scrubbed | [0014](0014-planner-request-privacy-and-unknown-ids.md) |
| D-16 | Memory: explicit preferences first (P1, P2) | [0037](0037-memory-and-personalisation.md) |
| D-17 | Jobs: arq and Redis, one per trip, resume after a crash | [0001](0001-job-queue-arq.md), [0011](0011-generation-jobs-and-limits.md), [0013](0013-planning-graph-and-checkpoints.md) |
| D-18 | Progress from real events, streamed with replay | [0012](0012-job-events-and-sse.md), [0018](0018-planning-screen-follows-job-events.md) |
| D-19 | Auth: short JWT, rotating refresh cookie | [0003](0003-sessions-jwt-and-rotating-refresh-tokens.md) |
| D-20 | Ownership in every query; 404 for others | [0035](0035-ownership-in-every-query.md) |
| D-21 | External failures: typed `Unavailable` | [0004](0004-geocoding-photon-and-offline-time-zones.md) |
| D-22 | Attribution where the data appears | [0004](0004-geocoding-photon-and-offline-time-zones.md), [0006](0006-places-overpass-batched-query.md), [0019](0019-itinerary-workspace.md), [0020](0020-map-panel.md) |
| D-23 | Map routes: OSRM geometry, or a dashed "approximate" line | [0007](0007-routing-osrm-and-straight-line-fallback.md), [0020](0020-map-panel.md) |
| D-24 | Trip length: 1–7 days; 8–14 behind an evaluation gate | [0005](0005-trip-model-choices-and-dates.md), [0055](0055-long-trips-behind-an-evaluation-gate.md) |
| D-25 | Demo: seeded read-only trips; planning off by default | [0023](0023-demo-mode.md), [0032](0032-deploying-the-demo.md) |
| D-26 | Coverage: 3 launch destinations, more through the audit | [0009](0009-coverage-tiers-checked-on-selection.md), [0010](0010-curated-datasets-and-coverage-audit.md), [0067](0067-mumbai-and-bangkok-through-the-audit.md) |
| D-27 | The assistant: a separate graph that proposes (P1) | [0038](0038-trip-assistant.md) |
