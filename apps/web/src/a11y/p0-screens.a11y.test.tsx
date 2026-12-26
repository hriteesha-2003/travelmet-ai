// T-406, NFR-007: axe on every P0 screen (§14: S1, S2, S4–S9, S14), S3 (T-106) and S10 (T-305), in the states a
// person meets them in. The bar is no serious or critical violation; these screens
// currently have none of any impact, and the test keeps it that way.
// Colour contrast is checked from the tokens instead (src/design-system/tokens.test.ts),
// and the keyboard pass is manual (docs/accessibility.md).
import { fireEvent, screen } from "@testing-library/react";
import { addDays, format } from "date-fns";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_PREFERENCES } from "@/features/preferences/preferences";
import { setAccessToken } from "@/lib/api/client";
import type { DestinationSuggestion, Job, JobEvent, JobLlmCalls, Trip } from "@/lib/api/generated";
import { axeFindings } from "@/test/axe";
import { ASHA, SIGNED_OUT, apiError, events, fakeApi, ok, renderApp, session } from "@/test/app";
import { goldenVersion, jaipurTrip, sharedPlan } from "@/test/fixtures";

const AT = "2027-01-03T10:00:00Z";

function ev(seq: number, type: JobEvent["type"], message: string, node: string | null = null, data = {}): JobEvent {
  return { job_id: "j1", seq, type, message, node, data, at: AT };
}

function job(status: Job["status"], error: Job["error"] = null): Job {
  return {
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
  };
}

const trips = (items: Trip[]) => ok({ items, next_cursor: null });
const planning = jaipurTrip({
  status: "planning",
  current_version_id: null,
  approved_version_id: null,
  active_job_id: "j1",
});
const draft = jaipurTrip({ id: "t2", status: "draft", current_version_id: null, approved_version_id: null });
const signedIn = { "POST /auth/refresh": session(ASHA) };

const JAIPUR: DestinationSuggestion = {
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
} as DestinationSuggestion;

const CALLS: JobLlmCalls = {
  job_id: "j1",
  calls: [
    {
      node: "planner",
      kind: "generate",
      attempt: 1,
      provider: "ollama",
      model: "qwen2.5:7b-instruct",
      input_tokens: 1800,
      output_tokens: 600,
      latency_ms: 21_000,
      outcome: "ok",
      at: AT,
    },
  ],
  summary: {
    calls: 1,
    answered: 1,
    outcomes: { ok: 1 },
    input_tokens: 1800,
    output_tokens: 600,
    calls_without_tokens: 0,
    latency_ms: 21_000,
    latency_p50_ms: 21_000,
    latency_p95_ms: 21_000,
  },
};

/** The page as rendered, checked by axe; the findings are listed by rule and element. */
async function expectNoViolations() {
  const found = await axeFindings();
  expect(found.map((f) => `${f.impact} ${f.id}: ${f.help} → ${f.targets.join(", ")}`)).toEqual([]);
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

// axe walks the whole page: a busy machine needs more than the 5 s default.
describe("P0 screens have no axe violations (T-406, NFR-007)", { timeout: 20_000 }, () => {
  it("S1 landing", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");
    await screen.findByRole("heading", { level: 1, name: "Your next journey, intelligently planned." });
    await expectNoViolations();
  });

  it("S2 log in, with the form's errors showing", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/login");
    await screen.findByRole("heading", { name: "Welcome back" });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    await expectNoViolations();
  });

  it("S2 log in after a refused sign-in", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/login": apiError(401, "invalid_credentials", "Email or password is incorrect."),
    });
    renderApp("/login");
    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "not-her-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    await screen.findByText("Email or password is incorrect.");
    await expectNoViolations();
  });

  it("S2 sign up", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/register");
    await screen.findByLabelText("Email");
    await expectNoViolations();
  });

  it("S4 dashboard with trips", async () => {
    fakeApi({ ...signedIn, "GET /trips": trips([jaipurTrip(), draft]) });
    renderApp("/dashboard");
    await screen.findByRole("heading", { name: "Hello, Asha" });
    await screen.findAllByText("Jaipur");
    await expectNoViolations();
  });

  it("S4 dashboard while the trips load, then with none yet", async () => {
    fakeApi({ ...signedIn, "GET /trips": trips([]) });
    renderApp("/dashboard");
    await screen.findByRole("status", { name: "Loading trips" });
    await expectNoViolations();
    await vi.waitFor(() => expect(screen.queryByRole("status", { name: "Loading trips" })).toBeNull());
    await expectNoViolations();
  });

  it("S2 forgot password, with the email's error showing", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/forgot-password");
    await screen.findByRole("heading", { name: "Reset your password" });
    fireEvent.click(screen.getByRole("button", { name: "Send the link" }));
    await screen.findByText("Enter your email address.");
    await expectNoViolations();
  });

  it("S2 reset password from a link", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/reset-password?token=k2p9Xw4fYt1qL0aZr8sNvB3mC6dE5hJ7uG");
    await screen.findByRole("heading", { name: "Choose a new password" });
    await expectNoViolations();
  });

  it("S11 profile", async () => {
    fakeApi({
      ...signedIn,
      "GET /users/me/preferences": ok({ ...NO_PREFERENCES, pace: "relaxed", saved_at: AT }),
      "GET /trips": trips([jaipurTrip({ id: "t9", group: "past", status: "approved" })]),
    });
    renderApp("/profile");
    await screen.findByRole("region", { name: "Preferences" });
    await screen.findByRole("link", { name: /Jaipur/ });
    await expectNoViolations();
  });

  it("S11 delete account, the dialog open with an error", async () => {
    fakeApi({
      ...signedIn,
      "GET /users/me/preferences": ok({ ...NO_PREFERENCES, saved_at: null }),
      "GET /trips": trips([]),
    });
    renderApp("/profile");
    fireEvent.click(await screen.findByRole("button", { name: "Delete account…" }));
    await screen.findByRole("dialog", { name: "Delete your account?" });
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    await screen.findByText("Enter your password.");
    await expectNoViolations();
  });

  it("S3 onboarding, a question", async () => {
    fakeApi(signedIn);
    renderApp("/onboarding");
    await screen.findByRole("heading", { level: 1, name: "What kind of trips do you enjoy?" });
    fireEvent.click(screen.getByRole("button", { name: "Cultural" }));
    await expectNoViolations();
  });

  it("S3 onboarding, the review", async () => {
    fakeApi(signedIn);
    renderApp("/onboarding");
    await screen.findByRole("heading", { level: 1, name: "What kind of trips do you enjoy?" });
    for (let i = 0; i < 6; i++) fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("heading", { level: 1, name: "Your preferences" });
    await expectNoViolations();
  });

  it("S5 create trip", async () => {
    fakeApi({ ...signedIn, "GET /destinations/supported": ok([]) });
    renderApp("/trips/new");
    await screen.findByRole("heading", { level: 1, name: "Plan a trip" });
    await expectNoViolations();
  });

  it("S5 create trip with the destination list open", async () => {
    fakeApi({
      ...signedIn,
      "GET /destinations/supported": ok([]),
      "GET /destinations/search": ok({ items: [JAIPUR] }),
    });
    renderApp("/trips/new");
    const input = await screen.findByLabelText("Destination");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "jaipur" } });
    await screen.findByRole("option", { name: /Jaipur/ });
    await expectNoViolations();
  });

  it("S5 create trip from saved preferences, with the budget suggested", async () => {
    fakeApi({
      ...signedIn,
      "GET /destinations/supported": ok([]),
      "GET /users/me/preferences": ok({
        ...NO_PREFERENCES,
        budget_band: "moderate",
        stay_tier: "budget",
        saved_at: AT,
      }),
      "GET /destinations/search": ok({ items: [JAIPUR] }),
      "GET /destinations/coverage": ok(JAIPUR.coverage),
      "GET /destinations/cheapest-plan": ok({
        slug: "jaipur",
        days: 3,
        travellers: 2,
        stay_tier: "budget",
        currency: "INR",
        amount_minor: {
          value: 1_000_000,
          source: { type: "derived", name: "Cheapest plan at this stay tier", status: "estimated" },
        },
        by_band: Object.fromEntries(
          (["tight", "moderate", "generous"] as const).map((b, i) => [
            b,
            {
              value: [1_050_000, 1_300_000, 2_000_000][i],
              source: { type: "derived", name: "Budget band × cheapest plan", status: "estimated" },
            },
          ]),
        ),
      }),
    });
    renderApp(`/trips/new?start=${format(addDays(new Date(), 30), "yyyy-MM-dd")}&days=3&travellers=2`);
    const input = await screen.findByLabelText("Destination");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "jaipur" } });
    fireEvent.click(await screen.findByText("Rajasthan, India"));
    await screen.findByRole("button", { name: "Use ₹13,000" });
    await expectNoViolations();
  });

  it("S6 planning in progress", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": events([
        ev(1, "job.started", "Planning started"),
        ev(2, "node.started", "Reading your trip", "load_context"),
        ev(3, "node.completed", "Planning 3 days in Jaipur", "load_context"),
        ev(4, "node.started", "Finding places that match your interests", "research_places"),
      ]),
      "GET /jobs/j1": ok(job("running")),
    });
    renderApp("/trips/t1/planning/j1");
    await screen.findByText("Finding places that match your interests");
    await expectNoViolations();
  });

  it("S6 plan ready, with the model calls open", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": events([
        ev(1, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" }),
      ]),
      "GET /jobs/j1": ok(job("succeeded")),
      "GET /jobs/j1/llm-calls": ok(CALLS),
    });
    renderApp("/trips/t1/planning/j1");
    fireEvent.click(await screen.findByText(/^Model calls:/));
    await expectNoViolations();
  });

  it("S14 generation failed, with retry", async () => {
    const error = {
      code: "places_unavailable",
      message: "Place data is unavailable right now. Try again in a few minutes.",
    };
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(planning),
      "GET /jobs/j1/events": events([
        ev(1, "node.started", "Finding places that match your interests", "research_places"),
        ev(2, "node.failed", error.message, "research_places", { code: error.code }),
        ev(3, "job.failed", error.message, null, { code: error.code }),
      ]),
      "GET /jobs/j1": ok(job("failed", error)),
    });
    renderApp("/trips/t1/planning/j1");
    await screen.findByRole("button", { name: "Try again" });
    await expectNoViolations();
  });

  it.each(["jaipur_proposed", "jaipur_needs_review"] as const)("S7 review: %s", async (name) => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip({ status: "in_review", approved_version_id: null })),
      "GET /versions/v1": ok(goldenVersion(name)),
    });
    renderApp("/trips/t1/review");
    await screen.findByRole("button", { name: "Reject" });
    await expectNoViolations();
  });

  it("S7 review, request changes open (T-212)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip({ status: "in_review", approved_version_id: null })),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed")),
    });
    renderApp("/trips/t1/review");
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    await screen.findByText("Days to plan again");
    await expectNoViolations();
  });

  async function openTrip() {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
    });
    renderApp("/trips/t1");
    await screen.findByText("City Palace");
  }

  it("S8 itinerary", async () => {
    await openTrip();
    await expectNoViolations();
  });

  it("S8 a stop rated, its reasons showing (T-306)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
      "GET /feedback": ok({
        items: [
          {
            id: "f1",
            target: { type: "activity", id: "act_01", version_id: "v1" },
            trip_id: "t1",
            rating: "down",
            reason: "too_far",
            place: null,
            created_at: AT,
            updated_at: AT,
          },
        ],
      }),
    });
    renderApp("/trips/t1");
    await screen.findByRole("button", { name: "Too far" });
    await expectNoViolations();
  });

  it("S8 editing a stop, the remove confirmation showing", async () => {
    await openTrip();
    fireEvent.click(screen.getAllByRole("button", { name: /^Edit / })[0]!);
    fireEvent.click(await screen.findByRole("button", { name: "Remove stop" }));
    await screen.findByRole("button", { name: "Keep it" });
    await expectNoViolations();
  });

  it("S8 an out-of-date plan, the delete dialog open (T-210)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip({ out_of_date: true })),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
    });
    renderApp("/trips/t1");
    await screen.findByText(/details changed after this plan was made/);
    fireEvent.click(screen.getByRole("button", { name: "Delete trip" }));
    await screen.findByRole("button", { name: "Keep the trip" });
    await expectNoViolations();
  });

  it("S5 editing a trip (T-210)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /destinations/supported": ok([]),
    });
    renderApp("/trips/t1/edit");
    await screen.findByRole("heading", { name: "Edit your trip" });
    await expectNoViolations();
  });

  it("S5 a Map-only trip's own cost estimates (T-214)", async () => {
    const trip = jaipurTrip();
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(
        jaipurTrip({
          destination: { ...trip.destination, slug: null, tier: "map_only" },
          cost_assumptions: { stay_per_night_minor: 300_000 },
        }),
      ),
      "GET /destinations/supported": ok([]),
    });
    renderApp("/trips/t1/edit");
    await screen.findByRole("group", { name: "Your own cost estimates (optional)" });
    await expectNoViolations();
  });

  it("S12 version history, a restore being confirmed", async () => {
    const summary = {
      status: "approved",
      created_from: "generation",
      created_at: AT,
      derived_from: null,
      issues: { critical: 0, warning: 1, info: 0 },
      stops: 9,
      typical_minor: 2_400_000,
      currency: "INR",
    } as const;
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip({ status: "in_review", current_version_id: "v2", approved_version_id: "v1" })),
      "GET /trips/t1/versions": ok({
        items: [
          {
            ...summary,
            id: "v2",
            version: 2,
            status: "proposed",
            created_from: "edit",
            derived_from: { version_id: "v1", version: 1 },
            changes: {
              compared_with: 1,
              days_changed: [1],
              stops_added: 1,
              stops_removed: 0,
              typical_delta_minor: 5000,
            },
          },
          { ...summary, id: "v1", version: 1, changes: null },
        ],
      }),
    });
    renderApp("/trips/t1/versions");
    fireEvent.click(await screen.findByRole("button", { name: "Restore version 1" }));
    await screen.findByRole("button", { name: "Keep the current plan" });
    await expectNoViolations();
  });

  it("S8 reordering, a stop picked up from the keyboard", async () => {
    await openTrip();
    const handle = screen.getAllByRole("button", { name: /^Move / })[0]!;
    fireEvent.keyDown(handle, { key: " " });
    fireEvent.keyDown(handle, { key: "ArrowDown" });
    await screen.findByText(/Moving to Day/);
    await expectNoViolations();
  });

  it("S8 replacing a stop, nothing left to offer", async () => {
    await openTrip();
    fireEvent.click(screen.getAllByRole("button", { name: /^Edit / })[0]!);
    fireEvent.click(await screen.findByRole("button", { name: "Replace with a nearby place" }));
    await screen.findByText(/No nearby places|We couldn't load nearby places/);
    await expectNoViolations();
  });

  it("S8 map", async () => {
    await openTrip();
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    await expectNoViolations();
  });

  it("S9 budget", async () => {
    await openTrip();
    fireEvent.click(screen.getByRole("button", { name: "Budget" }));
    await screen.findByRole("region", { name: "Budget" });
    await expectNoViolations();
  });

  it("S10 assistant, an answer with a suggested change (T-305)", async () => {
    const said = { created_at: AT, job_id: "j1", tools: [], notices: [], failed: false };
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
      "GET /trips/t1/assistant/messages": ok({
        trip_id: "t1",
        updated_at: AT,
        messages: [
          { ...said, id: "m1", role: "user", text: "Can we skip the Amber Fort?" },
          {
            ...said,
            id: "m2",
            role: "assistant",
            text: "Yes: removing it frees your first morning.",
            notices: ["The weather is unavailable right now: the weather service didn't answer."],
            proposal: {
              id: "p1",
              version_id: "v1",
              revision: 0,
              changes: [{ activity_id: "act_01", action: "remove", summary: "Remove Amber Fort from day 1" }],
              typical_before: "INR 36,850",
              typical_after: "INR 35,650",
              status: "proposed",
            },
          },
        ],
      }),
    });
    renderApp("/trips/t1");
    fireEvent.click(await screen.findByRole("button", { name: "Ask the assistant" }));
    await screen.findByRole("region", { name: "Suggested change" });
    await expectNoViolations();
  });

  it("S10 assistant, an empty chat with suggested questions (T-305)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
      "GET /trips/t1/assistant/messages": ok({ trip_id: "t1", updated_at: null, messages: [] }),
    });
    renderApp("/trips/t1");
    fireEvent.click(await screen.findByRole("button", { name: "Ask the assistant" }));
    await screen.findByRole("list", { name: "Suggested questions" });
    await expectNoViolations();
  });

  it("What we've learned, the clear dialog open (T-308)", async () => {
    fakeApi({
      ...signedIn,
      "GET /users/me/signals": ok({
        learned: [{ kind: "palace", direction: "less", up: [], down: ["Hawa Mahal", "City Palace"] }],
        forming: [{ kind: "fort", direction: null, up: ["Amber Fort"], down: [] }],
        min_places: 2,
      }),
    });
    renderApp("/learned");
    fireEvent.click(await screen.findByRole("button", { name: "Clear what we've learned" }));
    await screen.findByRole("dialog", { name: "Clear what we've learned?" });
    await expectNoViolations();
  });

  it("S14 rate limited: a plan refused past the hourly limit", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t2": ok(draft),
      "POST /trips/t2/generate": {
        status: 429,
        body: {
          error: { code: "rate_limited", message: "You can plan again in 12 minutes.", details: {}, request_id: "r1" },
        },
      },
    });
    renderApp("/trips/t2");
    fireEvent.click(await screen.findByRole("button", { name: "Plan the trip to Jaipur" }));
    await screen.findByText("You can plan again in 12 minutes.");
    await expectNoViolations();
  });

  it("S14 session expired", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/login?expired=1");
    await screen.findByRole("heading", { name: "Welcome back" });
    await expectNoViolations();
  });

  it("S13 a shared trip (T-408)", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT, "GET /shared/k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X": ok(sharedPlan()) });
    renderApp("/shared/k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X");
    await screen.findByText("City Palace");
    await expectNoViolations();
  });

  it("S8 share or export, a link made (T-408)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
      "GET /trips/t1/share": ok({ token: null, created_at: null }),
      "POST /trips/t1/share": ok({ token: "k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X", created_at: AT }),
    });
    renderApp("/trips/t1");
    fireEvent.click(await screen.findByRole("button", { name: "Share or export" }));
    fireEvent.click(await screen.findByRole("button", { name: "Create a link" }));
    await screen.findByRole("button", { name: "Copy link" });
    await expectNoViolations();
  });

  it("the plan to print or save as a PDF (T-408)", async () => {
    fakeApi({
      ...signedIn,
      "GET /trips/t1": ok(jaipurTrip()),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
    });
    renderApp("/trips/t1/print");
    await screen.findByText("City Palace");
    await expectNoViolations();
  });

  it("S14 page not found", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/nowhere");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the home page" })).toHaveAttribute("href", "/");
    await expectNoViolations();
  });
});

describe("keyboard (T-406, NFR-007)", () => {
  const FOCUSABLE =
    'a[href], button:not([disabled]), input:not([disabled]), select, textarea, summary, [tabindex]:not([tabindex="-1"])';

  it.each([
    ["/", { "POST /auth/refresh": SIGNED_OUT }],
    ["/login", { "POST /auth/refresh": SIGNED_OUT }],
    ["/dashboard", { ...signedIn, "GET /trips": trips([jaipurTrip()]) }],
  ])("the first stop on %s skips to the page's main content", async (path, replies) => {
    fakeApi(replies);
    renderApp(path);
    const main = await screen.findByRole("main");
    const skip = document.querySelector<HTMLElement>(FOCUSABLE)!;
    expect(skip).toHaveTextContent("Skip to main content");

    fireEvent.click(skip);

    expect(document.activeElement).toBe(main);
    expect(main).toHaveAttribute("id", "main");
  });
});
