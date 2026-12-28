#!/usr/bin/env node
// T-407, NFR-012: no P0 screen scrolls sideways at 360 px.
// T-412, §16.7: and none breaks the web image's Content Security Policy.
//
// Serves the built app (`npm run build` first) with `vite preview`, which sends the
// web image's security headers (security-headers.conf). Opens each P0 screen in
// headless Chrome at 360 × 780 (phone emulation), and fails if the page is wider than
// the viewport, if text is squeezed so narrow that words break (T-106), or if anything
// on it was blocked by the CSP. The API is faked inside
// the page, as in the unit tests, so nothing else needs to run. Map tiles are answered
// inside Chrome with a blank image: no traffic to openstreetmap.org, and the CSP still
// rules on each tile first (DevTools' own URL blocking would come before the CSP).
//
// Needs Google Chrome or Chromium (CHROME_PATH to choose one) and Node 22+ (its
// built-in WebSocket speaks Chrome's DevTools protocol; no packages are added).
//
//   node scripts/check-layout.mjs                 # every screen at 360 px
//   node scripts/check-layout.mjs --width 320     # another width
//   node scripts/check-layout.mjs --shots DIR     # also save a full-page PNG of each
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { securityHeaders } from "./security-headers.mjs";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const FIXTURES = join(WEB, "../../packages/contracts/fixtures/itinerary");
const PORT = 4179;
const BASE = `http://127.0.0.1:${PORT}`;

const args = process.argv.slice(2);
const option = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined);
const WIDTH = Number(option("--width") ?? 360);
const SHOTS = option("--shots");

// --- The fake API: the same shapes as src/test/app.tsx and src/test/fixtures.ts -----

const AT = "2027-01-03T10:00:00Z";
const ok = (body) => ({ status: 200, body });
const err = (status, code, message) => ({ status, body: { error: { code, message, details: {}, request_id: "r1" } } });
const ASHA = { id: "u1", name: "Asha", email: "asha@example.com", created_at: "2026-12-20T00:00:00Z", role: "user" };
const session = (user) => ok({ access_token: "a1", token_type: "bearer", expires_in: 900, user });
const SIGNED_OUT = err(401, "auth_required", "Please sign in again.");
const signedIn = { "POST /auth/refresh": session(ASHA) };
const anonymous = { "POST /auth/refresh": SIGNED_OUT };

function trip(over = {}) {
  return {
    id: "t1",
    destination: {
      slug: "jaipur",
      name: "Jaipur",
      region: "Rajasthan",
      country: "India",
      country_code: "IN",
      lat: 26.9,
      lon: 75.8,
      osm_id: null,
      tz: "Asia/Kolkata",
      tier: "curated",
      source: { type: "curated", name: "Travelmet", status: "verified" },
    },
    origin: null,
    start_date: "2027-02-10",
    end_date: "2027-02-12",
    days: 3,
    travellers: 2,
    budget: { amount_minor: 5_000_000, currency: "INR" },
    style: "cultural",
    interests: ["history", "photography", "food"],
    pace: "balanced",
    stay_tier: "mid_range",
    transport: "mixed",
    notes: null,
    status: "approved",
    group: "upcoming",
    current_version_id: "v1",
    approved_version_id: "v1",
    out_of_date: false,
    active_job_id: null,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...over,
  };
}

const version = (name, over = {}) => ({
  id: "v1",
  ...JSON.parse(readFileSync(join(FIXTURES, `${name}.json`), "utf8")),
  ...over,
});

// T-408: what `GET /shared/{token}` sends for the Jaipur plan, field by field as the API builds it.
const SHARE_TOKEN = "k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X";
function sharedPlan() {
  const { days: plan, budget, fx } = version("jaipur_proposed");
  const { destination, start_date, end_date, days, travellers } = trip();
  const { remaining_minor: _left, utilisation: _used, ...cost } = budget;
  return {
    destination,
    start_date,
    end_date,
    days,
    travellers,
    fx: fx ?? null,
    plan: plan.map((day) => ({ ...day, slots: day.slots.map((s) => ({ ...s, note: null, pinned: false })) })),
    cost,
    shared_at: AT,
  };
}

const job = (status, error = null) => ({
  id: "j1",
  trip_id: "t1",
  type: "generate",
  status,
  attempts: 1,
  error,
  result: null,
  events: [],
  created_at: AT,
  started_at: null,
  finished_at: null,
  updated_at: AT,
});

const ev = (seq, type, message, node = null, data = {}) => ({ job_id: "j1", seq, type, message, node, data, at: AT });
const stream = (list) => ({
  status: 200,
  stream: list.map((e) => `id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join(""),
});

const planning = trip({ status: "planning", current_version_id: null, approved_version_id: null, active_job_id: "j1" });
const draft = trip({ id: "t2", status: "draft", current_version_id: null, approved_version_id: null });
// A long name, to see that headings and cards wrap instead of widening the page.
const longName = trip({
  id: "t3",
  destination: { ...trip().destination, name: "Thiruvananthapuram Central Railway Station Area", region: "Kerala" },
});
const placesFailed = { code: "places_unavailable", message: "Place data is unavailable right now. Try again in a few minutes." };

const suggestion = {
  name: "Jaipur",
  region: "Rajasthan",
  country: "India",
  country_code: "IN",
  lat: 26.9155,
  lon: 75.819,
  kind: "city",
  osm_id: "R1",
  time_zone: { value: "Asia/Kolkata", source: { type: "derived", name: "timezonefinder", status: "verified" } },
  source: { type: "api_live", name: "Photon", status: "verified" },
  coverage: { tier: "curated", curated_slug: "jaipur", counts: null },
};

// S3 and S5 with saved preferences (T-106): hand-made, like the rest.
const START = new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10);
const savedPreferences = ok({
  styles: ["foodie"],
  interests: ["food", "art"],
  budget_band: "moderate",
  stay_tier: "budget",
  transport: "walking",
  pace: "packed",
  access_flags: [],
  saved_at: AT,
});
const cheapestPlan = ok({
  slug: "jaipur",
  days: 3,
  travellers: 2,
  stay_tier: "budget",
  currency: "INR",
  amount_minor: { value: 1_000_000, source: { type: "derived", name: "Cheapest plan at this stay tier", status: "estimated" } },
  by_band: Object.fromEntries(
    [["tight", 1_050_000], ["moderate", 1_300_000], ["generous", 2_000_000]].map(([band, value]) => [
      band,
      { value, source: { type: "derived", name: "Budget band × cheapest plan", status: "estimated" } },
    ]),
  ),
});

const call = (kind, attempt, outcome, latency_ms) => ({
  node: "planner",
  kind,
  attempt,
  provider: "ollama",
  model: "qwen2.5:7b-instruct-q4_K_M",
  input_tokens: 12_800,
  output_tokens: 3_600,
  latency_ms,
  outcome,
  at: AT,
});
const llmCalls = ok({
  job_id: "j1",
  calls: [call("generate", 1, "invalid_output", 61_000), call("repair", 1, "ok", 24_000)],
  summary: {
    calls: 2,
    answered: 2,
    outcomes: { invalid_output: 1, ok: 1 },
    input_tokens: 25_600,
    output_tokens: 7_200,
    calls_without_tokens: 0,
    latency_ms: 85_000,
    latency_p50_ms: 24_000,
    latency_p95_ms: 61_000,
  },
});

/**
 * Each screen: where to open it, what the API answers, the text that shows it is
 * ready, and any steps before measuring (click a button or link by its text, or
 * type into a field found by its label).
 */
// S10 (T-305): a question, and a reply with what was unavailable and a change to apply.
const saidAt = { created_at: "2027-01-03T10:00:00Z", job_id: "j1", tools: [], notices: [], failed: false };
const assistantChat = [
  { ...saidAt, id: "m1", role: "user", text: "Can we skip the Amber Fort and start later on day 1?" },
  {
    ...saidAt,
    id: "m2",
    role: "assistant",
    text: "Yes. Without the Amber Fort, day 1 starts at Johari Bazaar, so you can have a slow morning first.",
    tools: [{ name: "itinerary", status: "ok" }, { name: "weather", status: "unavailable" }],
    notices: ["The weather is unavailable right now: the weather service didn't answer."],
    proposal: {
      id: "p1",
      version_id: "v1",
      revision: 0,
      changes: [
        { activity_id: "act_01", action: "remove", summary: "Remove Amber Fort from day 1" },
        { activity_id: "act_02", action: "retime", start: "11:00", summary: "Start Johari Bazaar at 11:00 (now 13:30)" },
      ],
      typical_before: "INR 36,850",
      typical_after: "INR 35,650",
      status: "proposed",
    },
  },
];

const SCREENS = [
  { name: "S1 landing", path: "/", api: anonymous, ready: "Your next journey" },
  { name: "S1 about", path: "/about", api: { ...anonymous, "GET /health": ok({ status: "ok", database: "ok" }) }, ready: "About Travelmet AI" },
  { name: "S2 log in, errors showing", path: "/login", api: anonymous, ready: "Welcome back", steps: [{ click: "Log in" }] },
  { name: "S2 sign up", path: "/register", api: anonymous, ready: "Password" },
  { name: "S14 session expired", path: "/login?expired=1", api: anonymous, ready: "Welcome back" },
  { name: "S2 forgot password", path: "/forgot-password", api: anonymous, ready: "Reset your password" },
  { name: "S2 reset password", path: "/reset-password?token=k2p9Xw4fYt1qL0aZr8sNvB3mC6dE5hJ7uG", api: anonymous, ready: "Choose a new password" },
  {
    name: "S11 profile",
    path: "/profile",
    api: {
      ...signedIn,
      "GET /users/me/preferences": savedPreferences,
      "GET /trips": ok({ items: [trip({ id: "t9", group: "past", status: "approved" })], next_cursor: null }),
    },
    ready: "Where do you like to stay?",
    steps: [{ wait: "Jaipur" }],
  },
  {
    name: "S11 delete account dialog",
    path: "/profile",
    api: { ...signedIn, "GET /users/me/preferences": savedPreferences, "GET /trips": ok({ items: [], next_cursor: null }) },
    ready: "Delete account",
    steps: [{ click: "Delete account…" }, { wait: "Delete your account?" }, { click: "Delete my account" }, { wait: "Enter your password." }],
  },
  {
    name: "S4 dashboard",
    path: "/dashboard",
    api: { ...signedIn, "GET /trips": ok({ items: [trip(), draft, longName], next_cursor: null }) },
    ready: "Thiruvananthapuram",
  },
  { name: "S4 dashboard, no trips", path: "/dashboard", api: { ...signedIn, "GET /trips": ok({ items: [], next_cursor: null }) }, ready: "Hello, Asha" },
  { name: "S3 onboarding", path: "/onboarding", api: signedIn, ready: "What kind of trips do you enjoy?" },
  {
    name: "S3 onboarding, review",
    path: "/onboarding",
    api: signedIn,
    ready: "What kind of trips do you enjoy?",
    steps: [{ click: "Cultural" }, ...Array.from({ length: 6 }, () => ({ click: "Next" })), { wait: "Your preferences" }],
  },
  { name: "S5 create trip", path: "/trips/new", api: { ...signedIn, "GET /destinations/supported": ok([]) }, ready: "Plan a trip" },
  {
    name: "S5 create trip from saved preferences, budget suggested",
    path: `/trips/new?start=${START}&days=3&travellers=2`,
    api: {
      ...signedIn,
      "GET /destinations/supported": ok([]),
      "GET /users/me/preferences": savedPreferences,
      "GET /destinations/search": ok({ items: [suggestion] }),
      "GET /destinations/coverage": ok(suggestion.coverage),
      "GET /destinations/cheapest-plan": cheapestPlan,
    },
    ready: "Started from your saved preferences",
    steps: [{ type: ["Destination", "jaipur"] }, { wait: "Rajasthan, India" }, { click: "Jaipur" }, { wait: "Use ₹13,000" }],
  },
  {
    name: "S5 create trip, destination list open",
    path: "/trips/new",
    api: { ...signedIn, "GET /destinations/supported": ok([]), "GET /destinations/search": ok({ items: [suggestion] }) },
    ready: "Plan a trip",
    steps: [{ type: ["Destination", "jaipur"] }, { wait: "Rajasthan, India" }],
  },
  {
    name: "S6 planning in progress",
    path: "/trips/t1/planning/j1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": stream([
        ev(1, "job.started", "Planning started"),
        ev(2, "node.started", "Reading your trip", "load_context"),
        ev(3, "node.completed", "Planning 3 days in Jaipur", "load_context"),
        ev(4, "node.started", "Finding places that match your interests", "research_places"),
      ]),
      "GET /jobs/j1": ok(job("running")),
    },
    ready: "Finding places that match your interests",
  },
  {
    name: "S6 plan ready, model calls open",
    path: "/trips/t1/planning/j1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": stream([ev(1, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" })]),
      "GET /jobs/j1": ok(job("succeeded")),
      "GET /jobs/j1/llm-calls": llmCalls,
    },
    ready: "Model calls:",
    steps: [{ click: "Model calls:" }],
  },
  {
    name: "S14 generation failed",
    path: "/trips/t1/planning/j1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": stream([
        ev(1, "node.started", "Finding places that match your interests", "research_places"),
        ev(2, "node.failed", placesFailed.message, "research_places", { code: placesFailed.code }),
        ev(3, "job.failed", placesFailed.message, null, { code: placesFailed.code }),
      ]),
      "GET /jobs/j1": ok(job("failed", placesFailed)),
    },
    ready: "Try again",
  },
  ...["jaipur_proposed", "jaipur_needs_review"].map((name) => ({
    name: `S7 review, ${name}`,
    path: "/trips/t1/review",
    api: { ...signedIn, "GET /trips/t1": ok(trip({ status: "in_review", approved_version_id: null })), "GET /versions/v1": ok(version(name)) },
    ready: "Reject",
  })),
  {
    name: "S7 review, request changes open",
    path: "/trips/t1/review",
    api: { ...signedIn, "GET /trips/t1": ok(trip({ status: "in_review", approved_version_id: null })), "GET /versions/v1": ok(version("jaipur_proposed")) },
    ready: "Reject",
    steps: [{ click: "Request changes" }, { wait: "Days to plan again" }],
  },
  ...[
    ["S8 itinerary", []],
    ["S8 map", [{ click: "Map" }]],
    ["S9 budget", [{ click: "Budget" }]],
  ].map(([name, steps]) => ({
    name,
    path: "/trips/t1",
    api: { ...signedIn, "GET /trips/t1": ok(trip()), "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })) },
    ready: "City Palace",
    steps,
  })),
  {
    // T-306 (PERS-01): a stop rated, its reasons offered (one chosen).
    name: "S8 a stop rated",
    path: "/trips/t1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip()),
      "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })),
      "GET /feedback": ok({
        items: [{
          id: "f1", target: { type: "activity", id: "act_01", version_id: "v1" }, trip_id: "t1",
          rating: "down", reason: "too_far", place: null,
          created_at: "2027-01-03T10:00:00Z", updated_at: "2027-01-03T10:00:00Z",
        }],
      }),
    },
    ready: "City Palace",
    steps: [{ wait: "Wrong information" }],
  },
  {
    name: "S8 editing a stop",
    path: "/trips/t1",
    api: { ...signedIn, "GET /trips/t1": ok(trip()), "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })) },
    ready: "City Palace",
    steps: [{ click: "Edit stop" }, { wait: "Your note" }, { click: "Remove stop" }, { wait: "Keep it" }],
  },
  {
    name: "S5 edit trip",
    path: "/trips/t1/edit",
    api: { ...signedIn, "GET /trips/t1": ok(trip({ status: "approved", current_version_id: "v1", approved_version_id: "v1" })), "GET /destinations/supported": ok([]) },
    ready: "Edit your trip",
  },
  {
    // T-214 (TRIP-09): a Map-only trip takes the traveller's own cost estimates.
    name: "S5 edit Map-only trip, own cost estimates",
    path: "/trips/t1/edit",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip({
        destination: { ...trip().destination, slug: null, tier: "map_only" },
        cost_assumptions: { stay_per_night_minor: 300000, food_per_person_day_minor: 80000 },
      })),
      "GET /destinations/supported": ok([]),
    },
    ready: "Your own cost estimates (optional)",
  },
  {
    name: "S8 delete trip dialog, plan out of date",
    path: "/trips/t1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip({ status: "approved", current_version_id: "v1", approved_version_id: "v1", out_of_date: true })),
      "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })),
    },
    ready: "details changed after this plan was made",
    steps: [{ click: "Delete trip" }, { wait: "Keep the trip" }],
  },
  {
    name: "S12 version history, restore asked",
    path: "/trips/t1/versions",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip({ status: "in_review", current_version_id: "v2", approved_version_id: "v1" })),
      "GET /trips/t1/versions": ok({
        items: [
          {
            id: "v2", version: 2, status: "proposed", created_from: "edit", created_at: "2027-01-03T10:00:00Z",
            issues: { critical: 0, warning: 1, info: 0 }, derived_from: { version_id: "v1", version: 1 },
            stops: 8, typical_minor: 2_350_000, currency: "INR",
            changes: { compared_with: 1, days_changed: [1, 3], stops_added: 0, stops_removed: 1, typical_delta_minor: -50_000 },
          },
          {
            id: "v1", version: 1, status: "approved", created_from: "generation", created_at: "2027-01-02T10:00:00Z",
            issues: { critical: 0, warning: 1, info: 0 }, derived_from: null, stops: 9, typical_minor: 2_400_000,
            currency: "INR", changes: null,
          },
        ],
      }),
    },
    ready: "Version 1",
    steps: [{ click: "Restore version 1" }, { wait: "Keep the current plan" }],
  },
  // S10 (T-305): the assistant as a phone's sheet.
  ...[
    ["S10 assistant, a suggested change", assistantChat, "Suggested change"],
    ["S10 assistant, suggested questions", [], "Where can we eat near Amber Fort?"],
  ].map(([name, messages, wait]) => ({
    name,
    path: "/trips/t1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip()),
      "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })),
      "GET /trips/t1/assistant/messages": ok({ trip_id: "t1", updated_at: null, messages }),
    },
    ready: "City Palace",
    steps: [{ click: "Ask the assistant" }, { wait }],
  })),
  {
    // T-308 (PERS-03): what new plans use from the traveller's ratings, and clearing it.
    name: "What we've learned, clear dialog",
    path: "/learned",
    api: {
      ...signedIn,
      "GET /users/me/signals": ok({
        learned: [
          { kind: "palace", direction: "less", up: [], down: ["Hawa Mahal", "City Palace"] },
          { kind: "place_of_worship", direction: "more", up: ["Birla Mandir", "Galtaji Temple", "Moti Dungri Ganesh Temple"], down: [] },
        ],
        forming: [{ kind: "marketplace", direction: null, up: ["Johari Bazaar"], down: ["Bapu Bazaar"] }],
        min_places: 2,
      }),
    },
    ready: "Used in new plans",
    steps: [{ click: "Clear what we've learned" }, { wait: "Plans already made don't change" }],
  },
  {
    name: "S14 rate limited",
    path: "/trips/t2",
    api: {
      ...signedIn,
      "GET /trips/t2": ok(draft),
      "POST /trips/t2/generate": err(429, "rate_limited", "You can plan again in 12 minutes."),
    },
    ready: "No plan yet",
    steps: [{ click: "Plan the trip to Jaipur" }, { wait: "You can plan again in 12 minutes." }],
  },
  // T-408: a shared trip (S13), the share dialog with a link made, and the page to print.
  ...[
    ["S13 shared trip", []],
    ["S13 shared trip, map shown", [{ click: "Show the map" }], 1280], // from xl up the map is always shown
  ].map(([name, steps, below]) => ({
    name,
    path: `/shared/${SHARE_TOKEN}`,
    api: { ...anonymous, [`GET /shared/${SHARE_TOKEN}`]: ok(sharedPlan()) },
    ready: "City Palace",
    steps,
    below,
  })),
  { name: "S13 a link that doesn't work", path: "/shared/stopped", api: anonymous, ready: "This link doesn't work" },
  {
    name: "S8 share or export, a link made",
    path: "/trips/t1",
    api: {
      ...signedIn,
      "GET /trips/t1": ok(trip()),
      "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })),
      "GET /trips/t1/share": ok({ token: null, created_at: null }),
      "POST /trips/t1/share": ok({ token: SHARE_TOKEN, created_at: AT }),
    },
    ready: "City Palace",
    steps: [{ click: "Share or export" }, { click: "Create a link" }, { wait: "Copy link" }],
  },
  {
    name: "Print page",
    path: "/trips/t1/print",
    api: { ...signedIn, "GET /trips/t1": ok(trip()), "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })) },
    ready: "City Palace",
  },
  { name: "S14 page not found", path: "/nowhere", api: anonymous, ready: "Page not found" },
  // Long names: one long word in a display heading must wrap, not widen the page.
  {
    name: "S8 itinerary, long destination name",
    path: "/trips/t3",
    api: {
      ...signedIn,
      "GET /trips/t3": ok(longName),
      "GET /versions/v1": ok(version("jaipur_proposed", { status: "approved" })),
    },
    ready: "City Palace",
  },
  {
    name: "S6 planning, long destination name",
    path: "/trips/t3/planning/j1",
    api: {
      ...signedIn,
      "GET /trips/t3": ok({ ...longName, status: "planning", current_version_id: null, approved_version_id: null, active_job_id: "j1" }),
      "GET /jobs/j1/events": stream([ev(1, "node.started", "Reading your trip", "load_context")]),
      "GET /jobs/j1": ok(job("running")),
    },
    ready: "Reading your trip",
  },
].filter((screen) => screen.below == null || WIDTH < screen.below); // `below`: a control only narrower screens have

/** Runs in the page before the app: answers /api/* from `replies`, as fakeApi does. */
function fakeApiSource(replies) {
  return `(() => {
    const replies = ${JSON.stringify(replies)};
    const real = window.fetch.bind(window);
    window.fetch = async (input, init = {}) => {
      const url = new URL(typeof input === "string" ? input : input.url, location.href);
      if (url.origin !== location.origin || !(url.pathname.startsWith("/api/") || url.pathname === "/health")) {
        return real(input, init);
      }
      const key = (init.method || "GET").toUpperCase() + " " + url.pathname.replace("/api/v1", "") + url.search;
      const reply = replies[key] ?? replies[key.split("?")[0]] ??
        { status: 404, body: { error: { code: "not_found", message: "Not found.", details: {}, request_id: "r1" } } };
      if (reply.stream !== undefined) {
        return new Response(reply.stream, { status: reply.status, headers: { "Content-Type": "text/event-stream" } });
      }
      return new Response(JSON.stringify(reply.body), { status: reply.status, headers: { "Content-Type": "application/json" } });
    };
  })();`;
}

// --- Chrome over the DevTools protocol --------------------------------------------

function chromePath() {
  const candidates = [
    process.env.CHROME_PATH,
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  ].filter(Boolean);
  const found = candidates.find((p) => existsSync(p));
  if (!found) throw new Error("No Chrome or Chromium found; set CHROME_PATH.");
  return found;
}

function launchChrome(profile) {
  const flags = [
    "--headless=new",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
    "--disable-gpu",
    "--lang=en-US",
  ];
  // CI runners restrict the user namespaces Chrome's sandbox needs. Only local pages load.
  if (process.env.CI) flags.push("--no-sandbox");
  const chrome = spawn(chromePath(), [...flags, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  const endpoint = new Promise((resolve, reject) => {
    let log = "";
    chrome.stderr.on("data", (chunk) => {
      log += chunk;
      const match = log.match(/DevTools listening on (ws:\/\/\S+)/);
      if (match) resolve(match[1]);
    });
    chrome.on("exit", (code) => reject(new Error(`Chrome exited (${code}):\n${log}`)));
  });
  return { chrome, endpoint };
}

class Cdp {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.handlers = new Map();
    this.ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.method) {
        this.handlers.get(message.method)?.(message.params, message.sessionId);
        return;
      }
      const waiter = this.pending.get(message.id);
      if (!waiter) return;
      this.pending.delete(message.id);
      if (message.error) waiter.reject(new Error(`${waiter.method}: ${message.error.message}`));
      else waiter.resolve(message.result);
    });
    this.open = new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
  }

  on(method, handler) {
    this.handlers.set(method, handler);
  }

  send(method, params = {}, sessionId) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject, method }));
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function evaluate(cdp, session, expression) {
  const { result, exceptionDetails } = await cdp.send(
    "Runtime.evaluate",
    { expression, returnByValue: true, awaitPromise: true },
    session,
  );
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
  return result.value;
}

async function waitForText(cdp, session, text, timeoutMs = 10_000) {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    if (await evaluate(cdp, session, `document.body?.innerText.includes(${JSON.stringify(text)})`)) return;
    await sleep(100);
  }
  throw new Error(`"${text}" never appeared`);
}

// Clicks the first button, link or disclosure whose text or aria-label starts with `text`.
const clickSource = (text) => `(() => {
  const target = [...document.querySelectorAll("button, a, summary, [role=tab], [role=option]")]
    .find((el) => [el.textContent, el.getAttribute("aria-label")].some((n) => n?.trim().startsWith(${JSON.stringify(text)})));
  if (!target) throw new Error("nothing to click: " + ${JSON.stringify(text)});
  target.click();
})()`;

// Focuses the field labelled `label` (its <label>, aria-label or aria-labelledby).
const focusSource = (label) => `(() => {
  const named = (el) => [el.getAttribute("aria-label"), ...(el.getAttribute("aria-labelledby") ?? "").split(" ")
    .map((id) => document.getElementById(id)?.textContent), ...[...(el.labels ?? [])].map((l) => l.textContent)];
  const field = [...document.querySelectorAll("input, textarea")]
    .find((el) => named(el).some((n) => n?.trim() === ${JSON.stringify(label)}));
  if (!field) throw new Error("no field: " + ${JSON.stringify(label)});
  field.focus();
})()`;

/** How much wider than the viewport the page is, the widest elements that stick out, and crushed text. */
const MEASURE = `(() => {
  const viewport = document.documentElement.clientWidth;
  const width = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
  const clipped = (el) => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      if (getComputedStyle(p).overflowX !== "visible") return true;
    }
    return false;
  };
  const describe = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") +
    (typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\\s+/).slice(0, 4).join(".") : "") +
    ' "' + (el.textContent ?? "").trim().slice(0, 40) + '"';
  const out = [];
  for (const el of document.querySelectorAll("body *")) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || clipped(el)) continue;
    if (r.right > viewport + 0.5) out.push({ over: Math.round(r.right - viewport), what: describe(el) });
  }
  out.sort((a, b) => b.over - a.over);

  // Text squeezed into a column narrower than a word: more lines than words means a word
  // was broken mid-word. Such a page doesn't scroll sideways, so the width alone misses it.
  const crushed = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent.trim();
    const parent = node.parentElement;
    if (text.length < 4 || !parent) continue;
    const box = parent.getBoundingClientRect();
    if (box.width <= 1 || box.height <= 1) continue; // visually hidden text for screen readers
    const range = document.createRange();
    range.selectNodeContents(node);
    const lines = new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top))).size;
    const words = text.split(/[\\s\\-–—/]+/).filter(Boolean).length;
    if (lines > words) crushed.push(lines + " lines for " + JSON.stringify(text.slice(0, 30)) + " in " + describe(parent));
  }
  return { viewport, width, offenders: out.slice(0, 8), crushed: crushed.slice(0, 8) };
})()`;

// Collects every CSP violation on the page. DevTools scripts like this one and the fake
// API are exempt from the page's CSP; everything the app itself loads or runs is not.
// A 1 × 1 transparent PNG, for every map tile.
const BLANK_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";

const CSP_WATCH = `window.__csp = [];
document.addEventListener("securitypolicyviolation", (e) => window.__csp.push(
  e.effectiveDirective + " blocked " + (e.blockedURI || "inline") +
  (e.sourceFile ? " (" + e.sourceFile.split("/").pop() + ":" + e.lineNumber + ")" : "")));`;

async function check(cdp, screen) {
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  try {
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: WIDTH, height: 780, deviceScaleFactor: 2, mobile: true }, sessionId);
    await cdp.send("Fetch.enable", { patterns: [{ urlPattern: "*openstreetmap.org*" }] }, sessionId);
    await cdp.send("Page.enable", {}, sessionId);
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: CSP_WATCH }, sessionId);
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: fakeApiSource(screen.api) }, sessionId);
    await cdp.send("Page.navigate", { url: BASE + screen.path }, sessionId);
    await waitForText(cdp, sessionId, screen.ready);
    for (const step of screen.steps ?? []) {
      if (step.click) await evaluate(cdp, sessionId, clickSource(step.click));
      if (step.type) {
        await evaluate(cdp, sessionId, focusSource(step.type[0]));
        await cdp.send("Input.insertText", { text: step.type[1] }, sessionId);
      }
      if (step.wait) await waitForText(cdp, sessionId, step.wait);
      await sleep(150);
    }
    await sleep(400); // fonts, transitions and the map settle
    const measured = await evaluate(cdp, sessionId, MEASURE);
    measured.csp = [...new Set(await evaluate(cdp, sessionId, "window.__csp"))];
    if (SHOTS) {
      const { data } = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true }, sessionId);
      writeFileSync(join(SHOTS, `${screen.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}.png`), Buffer.from(data, "base64"));
    }
    return measured;
  } finally {
    await cdp.send("Target.closeTarget", { targetId });
  }
}

// --- Run ---------------------------------------------------------------------------

async function waitForServer(url, timeoutMs = 20_000) {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      // not up yet
    }
    await sleep(200);
  }
  throw new Error(`${url} did not start`);
}

/** The layout check means nothing for the CSP unless the server really sends it. */
async function expectSecurityHeaders(url) {
  const response = await fetch(url);
  for (const [name, value] of Object.entries(securityHeaders())) {
    if (response.headers.get(name) !== value) throw new Error(`${url} did not send ${name} from security-headers.conf`);
  }
}

async function main() {
  if (!existsSync(join(WEB, "dist/index.html"))) throw new Error("No build: run `npm run build` first.");
  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  const preview = spawn(join(WEB, "node_modules/.bin/vite"), ["preview", "--port", String(PORT), "--strictPort", "--host", "127.0.0.1"], {
    cwd: WEB,
    stdio: "ignore",
  });
  const profile = mkdtempSync(join(tmpdir(), "layout-check-"));
  const { chrome, endpoint } = launchChrome(profile);
  let failed = 0;
  try {
    await waitForServer(BASE);
    await expectSecurityHeaders(`${BASE}/dashboard`);
    const cdp = new Cdp(await endpoint);
    await cdp.open;
    cdp.on("Fetch.requestPaused", ({ requestId }, sessionId) =>
      cdp
        .send("Fetch.fulfillRequest", { requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "image/png" }], body: BLANK_PNG }, sessionId)
        .catch(() => {}), // the tab may already be closed
    );
    console.log(`P0 screens at ${WIDTH} px (T-407, NFR-012), under the site's CSP (T-412)`);
    for (const screen of SCREENS) {
      try {
        const { viewport, width, offenders, crushed, csp } = await check(cdp, screen);
        if (width > viewport || crushed.length || csp.length) {
          failed++;
          if (width > viewport) console.log(`  FAIL ${screen.name}: ${width} px wide in a ${viewport} px viewport`);
          for (const o of width > viewport ? offenders : []) console.log(`         +${o.over} px  ${o.what}`);
          if (crushed.length) console.log(`  FAIL ${screen.name}: text squeezed narrower than a word`);
          for (const c of crushed) console.log(`         ${c}`);
          if (csp.length) console.log(`  FAIL ${screen.name}: blocked by the CSP`);
          for (const v of csp) console.log(`         ${v}`);
        } else {
          console.log(`  ok   ${screen.name}`);
        }
      } catch (error) {
        failed++;
        console.log(`  FAIL ${screen.name}: ${error.message}`);
      }
    }
    cdp.ws.close();
  } finally {
    chrome.kill();
    preview.kill();
    await sleep(200);
    rmSync(profile, { recursive: true, force: true });
  }
  console.log(failed ? `${failed} of ${SCREENS.length} screens failed.` : `All ${SCREENS.length} screens fit, with nothing blocked.`);
  process.exit(failed ? 1 : 0);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
