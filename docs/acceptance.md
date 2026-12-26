# Acceptance criteria (§23) and the P0 checklist (§27.2)

Each of §23's criteria is checked by a test, an evaluation case or a release-checklist
step. This page names them, and says where each criterion stands on 2026-12-26.

**On 2026-12-26:** 19 of the 27 pass on the build machine, 4 of them with a part that
runs only in CI. The other 8 wait on something the build machine can't give:

- **A model:** AC-03 (the reload check), AC-09 and AC-11 (their quality cases), AC-13
  (the demo's recordings), AC-14 and AC-27 (the baseline report), and AC-22 (answers
  from a real model).
- **Hosting and a hand check:** AC-16 (the deployed demo, and the keyboard pass).

| Status | Meaning |
| --- | --- |
| Passes | Every automated check named passes on the build machine. |
| Passes, CI part | As above, and a part runs only in CI, against real MongoDB and Redis. |
| Needs a model | A part can only run with Ollama or a hosted model. |
| Needs hosting | A part needs the public demo deployed. |
| Manual | A part is a check by hand. |

The commands are in the README's [Tests and checks](../README.md#tests-and-checks). E01–E18
need a model; E19–E30 don't, and run in CI ([architecture.md](architecture.md#evaluation)).

## P0, local (end of M1)

| AC | Criterion | Checked by | Status |
| --- | --- | --- | --- |
| AC-01 | Register, log in, refresh silently, log out; another user's trip is 404 | [test_register.py](../apps/api/tests/unit/test_register.py), [test_sessions.py](../apps/api/tests/unit/test_sessions.py) (rotation, reuse, logout), [client.test.ts](../apps/web/src/lib/api/client.test.ts) (a 401 refreshes once and retries), [auth.test.tsx](../apps/web/src/features/auth/auth.test.tsx), [test_cross_user_mongodb.py](../apps/api/tests/integration/test_cross_user_mongodb.py) (404 on every user-owned endpoint), [test_route_inventory.py](../apps/api/tests/unit/test_route_inventory.py) | Passes, CI part |
| AC-02 | A valid 1–7 day trip to each launch destination, with its coverage tier | [CreateTripPage.test.tsx](../apps/web/src/features/trips/CreateTripPage.test.tsx) (Kolkata, Jaipur and Singapore, shown Curated, 1, 4 and 7 days), [rules.test.ts](../apps/web/src/features/trips/rules.test.ts) and [test_trip_rules_shared.py](../apps/api/tests/unit/test_trip_rules_shared.py) (both sides refuse the same inputs), [test_destinations.py](../apps/api/tests/unit/test_destinations.py) | Passes |
| AC-03 | Generation is a background job; S6 shows only real stage events, in order; a reload reattaches | [test_generation_api.py](../apps/api/tests/unit/test_generation_api.py), [test_job_events.py](../apps/api/tests/unit/test_job_events.py) (a reconnect resumes without gaps or duplicates), [follow.test.ts](../apps/web/src/features/planning/follow.test.ts) (the screen from events only), [PlanningPage.test.tsx](../apps/web/src/features/planning/PlanningPage.test.tsx), [test_queue_redis.py](../apps/api/tests/integration/test_queue_redis.py) (a real arq worker). By hand: reload during a real plan | Passes, CI part. The reload check needs a model |
| AC-04 | The LangGraph workflow, one LLM node, at most 6 calls, each recorded | [test_planning_graph.py](../apps/api/tests/unit/test_planning_graph.py), [test_planning_revisions.py](../apps/api/tests/unit/test_planning_revisions.py) (six calls, then the job fails), E25 (exactly 6), [test_structured_output.py](../apps/api/tests/unit/test_structured_output.py), [test_llm_calls_api.py](../apps/api/tests/unit/test_llm_calls_api.py) | Passes |
| AC-05 | Every place is a candidate; why lines pass the filters | [test_planning_planner.py](../apps/api/tests/unit/test_planning_planner.py) (an unknown id is rejected and repaired), [test_planning_critic.py](../apps/api/tests/unit/test_planning_critic.py) (why-line rules), [test_injection_osm_names.py](../apps/api/tests/unit/test_injection_osm_names.py), E26 | Passes |
| AC-06 | The critic detects, fixes or flags every §10.4 check | [test_planning_critic.py](../apps/api/tests/unit/test_planning_critic.py) (a fixture for each check), [test_planning_hours.py](../apps/api/tests/unit/test_planning_hours.py), E24–E30 | Passes |
| AC-07 | The budget's lines, each with its source; no LLM | [test_planning_budget.py](../apps/api/tests/unit/test_planning_budget.py) (§8.5 in minor units), [test_activity_edits.py](../apps/api/tests/unit/test_activity_edits.py) (worked out again with no LLM call), [budget.test.tsx](../apps/web/src/features/budget/budget.test.tsx), [itinerary.test.tsx](../apps/web/src/features/itinerary/itinerary.test.tsx) | Passes |
| AC-08 | Day markers and routes, dashed fallbacks, OSM attribution | [map.test.tsx](../apps/web/src/features/itinerary/map/map.test.tsx) (MAP-01, MAP-05, MAP-06), [test_routing.py](../apps/api/tests/unit/test_routing.py), E21 | Passes |
| AC-09 | Weather is a forecast, a labelled average, or unavailable | [test_weather.py](../apps/api/tests/unit/test_weather.py), [itinerary.test.tsx](../apps/web/src/features/itinerary/itinerary.test.tsx) (each state, and Open-Meteo's credit), E22; E08 and E12 | Passes. E08 and E12 need a model |
| AC-10 | Approve or reject; `needs_review` needs acknowledgement; versions saved automatically | [test_planning_review.py](../apps/api/tests/unit/test_planning_review.py), [test_review_api.py](../apps/api/tests/unit/test_review_api.py), [test_planning_save.py](../apps/api/tests/unit/test_planning_save.py), [review.test.tsx](../apps/web/src/features/review/review.test.tsx) | Passes |
| AC-11 | Map-only gives a plan with costs unavailable; Insufficient is refused with a reason | [test_coverage.py](../apps/api/tests/unit/test_coverage.py) (E16–E18-style fixtures), [honest-states.test.tsx](../apps/web/src/features/itinerary/honest-states.test.tsx); E16–E18 | Passes. E16–E18 need a model |
| AC-12 | External failures behave as §17 says | E19–E23 ([test_robustness.py](../apps/api/tests/eval/test_robustness.py)), and each adapter's tests: [test_geocoding.py](../apps/api/tests/unit/test_geocoding.py), [test_places.py](../apps/api/tests/unit/test_places.py), [test_routing.py](../apps/api/tests/unit/test_routing.py), [test_weather.py](../apps/api/tests/unit/test_weather.py), [test_fx.py](../apps/api/tests/unit/test_fx.py), [test_wiki.py](../apps/api/tests/unit/test_wiki.py) | Passes |

## P0, release (end of M2)

| AC | Criterion | Checked by | Status |
| --- | --- | --- | --- |
| AC-13 | The demo opens a seeded trip without calling an LLM | [test_demo_seed.py](../apps/api/tests/unit/test_demo_seed.py), [demo.test.tsx](../apps/web/src/features/demo/demo.test.tsx), [test_smoke_deploy.py](../apps/api/tests/unit/test_smoke_deploy.py); release step 5 in [deploy.md](deploy.md) | Needs a model: `data/demo/` has no recordings yet, and they come from real runs ([deploy.md](deploy.md#known-gaps)) |
| AC-14 | A baseline report with measured values is published | The runner and the report: [test_eval_runner.py](../apps/api/tests/unit/test_eval_runner.py), [test_eval_results.py](../apps/api/tests/unit/test_eval_results.py) | Needs a model: there is no `docs/eval-report.md` until the T-402 baseline runs |
| AC-15 | Security tests and audits pass; no personal data in LLM payloads or logs | [test_security_m1.py](../apps/api/tests/unit/test_security_m1.py), [test_security_m2.py](../apps/api/tests/unit/test_security_m2.py), [test_security_m4.py](../apps/api/tests/unit/test_security_m4.py) (each check and where it lives), [test_log_scrub.py](../apps/api/tests/unit/test_log_scrub.py), [test_planning_privacy.py](../apps/api/tests/unit/test_planning_privacy.py), pip-audit and npm audit | Passes, CI part. On 2026-12-26 pip-audit found nothing; npm audit found nothing in production packages, and 3 moderate advisories in dev-only ones, under the gate |
| AC-16 | Zero serious axe issues; 360, 768 and 1280 px; reduced motion; the deployed demo works | [p0-screens.a11y.test.tsx](../apps/web/src/a11y/p0-screens.a11y.test.tsx), `check:layout` at all three widths (in CI), [motion.test.tsx](../apps/web/src/design-system/motion/motion.test.tsx), `smoke_deploy.py`, the keyboard pass in [accessibility.md](accessibility.md) | Automated parts pass. The keyboard pass is manual, and the deployed demo needs hosting |

## P1 and P2 (M3–M5)

| AC | Criterion | Checked by | Status |
| --- | --- | --- | --- |
| AC-17 | Edit, remove, reorder, pin and replace; the budget updates with no LLM call | [test_activity_edits.py](../apps/api/tests/unit/test_activity_edits.py), [test_alternatives.py](../apps/api/tests/unit/test_alternatives.py), [edits.test.tsx](../apps/web/src/features/itinerary/edits.test.tsx) (editing, keyboard reordering, replacing) | Passes |
| AC-18 | Regenerating a day leaves other days and pins unchanged | [test_planning_regenerate.py](../apps/api/tests/unit/test_planning_regenerate.py), [edits.test.tsx](../apps/web/src/features/itinerary/edits.test.tsx) | Passes |
| AC-19 | History restores an earlier plan as a new version | [test_version_history.py](../apps/api/tests/unit/test_version_history.py), [test_versioning.py](../apps/api/tests/unit/test_versioning.py), [history.test.tsx](../apps/web/src/features/history/history.test.tsx) | Passes |
| AC-20 | Descriptions and images credited; others never shown | [test_wiki.py](../apps/api/tests/unit/test_wiki.py), [about.test.tsx](../apps/web/src/features/itinerary/about.test.tsx), [security-headers.test.ts](../apps/web/src/app/security-headers.test.ts) (images from upload.wikimedia.org only) | Passes |
| AC-21 | Saved preferences persist and pre-fill new trips | [test_preferences.py](../apps/api/tests/unit/test_preferences.py), [test_preferences_mongodb.py](../apps/api/tests/integration/test_preferences_mongodb.py), [onboarding.test.tsx](../apps/web/src/features/preferences/onboarding.test.tsx), [prefill.test.tsx](../apps/web/src/features/trips/prefill.test.tsx) | Passes, CI part |
| AC-22 | The assistant answers from the trip and says when data is unavailable | [test_assistant_graph.py](../apps/api/tests/unit/test_assistant_graph.py) (a failed tool says "unavailable"), [test_assistant_chat.py](../apps/api/tests/unit/test_assistant_chat.py), [AssistantPanel.test.tsx](../apps/web/src/features/assistant/AssistantPanel.test.tsx) | Passes with the fake model. How well a real model answers needs one |
| AC-23 | Assistant changes only through Apply, as a new version | [test_assistant_proposals.py](../apps/api/tests/unit/test_assistant_proposals.py), [test_injection_assistant.py](../apps/api/tests/unit/test_injection_assistant.py), [AssistantPanel.test.tsx](../apps/web/src/features/assistant/AssistantPanel.test.tsx) | Passes |
| AC-24 | Feedback stored; one rating changes nothing | [test_feedback.py](../apps/api/tests/unit/test_feedback.py), [test_feedback_mongodb.py](../apps/api/tests/integration/test_feedback_mongodb.py), [test_signals.py](../apps/api/tests/unit/test_signals.py), [feedback.test.tsx](../apps/web/src/features/feedback/feedback.test.tsx) | Passes, CI part |
| AC-25 | Share links read-only and revocable; PDF and .ics work | [test_sharing.py](../apps/api/tests/unit/test_sharing.py) (nothing private, one link until sharing stops, the calendar's times), [sharing.test.tsx](../apps/web/src/features/sharing/sharing.test.tsx), `check:layout`'s print page (the PDF is the browser's, ADR 0065) | Passes |
| AC-26 | Motion respects reduced motion and never implies work not happening | [motion.test.tsx](../apps/web/src/design-system/motion/motion.test.tsx) (a stage's check pops only when its event arrives), [follow.test.ts](../apps/web/src/features/planning/follow.test.ts) | Passes |
| AC-27 | Setup guide, architecture page, ADRs, evaluation report and walkthrough current | [test_docs.py](../apps/api/tests/unit/test_docs.py) (links and anchors resolve, the ADR index is complete, every §25 decision is recorded); the [walkthrough](walkthrough.md) covers M3–M5 | Needs a model: the evaluation report waits on the baseline (AC-14) |

## The P0 checklist (§27.2)

Every task in the checklist is built. What is left is what the build machine can't do.

| Item | Tasks | Stands |
| --- | --- | --- |
| Foundations; the local model verified (A-08, A-09) | T-001–T-008 | Built. The model check needs a model ([assumptions.md](assumptions.md#a-08-and-a-09-the-local-model)) |
| Auth with rotation and reuse detection | T-101–T-104 | Done |
| Geocoding, coverage tiers, trip creation and list | T-107–T-111, T-134 | Done |
| Overpass, OSRM, Open-Meteo and Frankfurter adapters with caching | T-113–T-115, T-211 | Done |
| Curated datasets and audits for 3 destinations | T-116 | Done |
| Schema and provenance validators | T-112 | Done |
| LLM provider and structured output | T-117, T-118 | Done |
| Jobs, events and SSE | T-119, T-120 | Done |
| Graph nodes, Planner, critic and auto-fix, save version | T-121–T-125 | Done |
| Human review interrupt and resume | T-130 | Done |
| Planning screen, workspace, map, budget | T-126–T-129 | Done |
| Review bar and honest-data components | T-130, T-133 | Done |
| Demo mode and minimal landing | T-131, T-132 | Built. The demo's recordings need a model (AC-13) |
| Security tests; AC-01 to AC-12 pass locally | T-135 | Done. AC-09 and AC-11's quality cases need a model |
| Evaluation dataset, runner and baseline report | T-401–T-403 | Built. The baseline needs a model (AC-14) |
| Rate limits, accessibility, responsive, hardening | T-404, T-406, T-407, T-412 | Done. T-406's keyboard pass is manual |
| Deployment and documentation; AC-13 to AC-16 pass | T-409, T-410 | Runbook, smoke test and docs done. Deploying is the owner's |
