import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TripCard } from "@/features/trips/TripCard";
import type { Job, JobEvent, JobLlmCalls, Trip } from "@/lib/api/generated";

import { PlanningPage } from "./PlanningPage";

const TRIP = "t1";
const JOB = "j1";

function ev(seq: number, type: JobEvent["type"], message: string, node: string | null = null, data = {}): JobEvent {
  return { job_id: JOB, seq, type, message, node, data, at: "2027-01-03T10:00:00Z" };
}

function trip(over: Partial<Trip> = {}): Trip {
  return {
    id: TRIP,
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
    start_date: "2027-01-10",
    end_date: "2027-01-12",
    days: 3,
    travellers: 2,
    budget: { amount_minor: 2_500_000, currency: "INR" },
    style: "cultural",
    interests: ["history"],
    pace: "balanced",
    stay_tier: "mid_range",
    transport: "mixed",
    notes: null,
    status: "planning",
    group: "upcoming",
    current_version_id: null,
    approved_version_id: null,
    out_of_date: false,
    active_job_id: JOB,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...over,
  };
}

function job(id: string, status: Job["status"], error: Job["error"] = null): Job {
  return {
    id,
    trip_id: TRIP,
    type: "generate",
    status,
    attempts: 1,
    error,
    result: null,
    events: [],
    created_at: "2027-01-03T10:00:00Z",
    started_at: null,
    finished_at: null,
    updated_at: "2027-01-03T10:00:00Z",
  };
}

/** An event stream the test feeds one event at a time. */
function liveStream() {
  const encoder = new TextEncoder();
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) });
  return {
    body,
    send: (e: JobEvent) =>
      controller.enqueue(encoder.encode(`id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`)),
    close: () => controller.close(),
  };
}

const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });

/** The backend: the trip, each job's stream and document, and POST /generate. */
function fakeApi({
  streams = {},
  jobs = {},
  generate = json({ job_id: "j2" }, 202),
  tripOver = {},
  llmCalls = {},
}: {
  streams?: Record<string, ReadableStream<Uint8Array>>;
  jobs?: Record<string, Job>;
  generate?: Response;
  tripOver?: Partial<Trip>;
  llmCalls?: Record<string, JobLlmCalls>;
}) {
  const posts: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace("/api/v1", "");
      const events = path.match(/^\/jobs\/(\w+)\/events$/);
      if (events) {
        const body = streams[events[1]!];
        return body
          ? new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } })
          : json({ error: { code: "job_not_found", message: "Job not found." } }, 404);
      }
      const calls = path.match(/^\/jobs\/(\w+)\/llm-calls$/);
      if (calls) {
        const found = llmCalls[calls[1]!];
        return found ? json(found) : json({ error: { code: "job_not_found", message: "Job not found." } }, 404);
      }
      const read = path.match(/^\/jobs\/(\w+)\?after=\d+$/);
      if (read) return json(jobs[read[1]!] ?? job(read[1]!, "running"));
      const cancel = path.match(/^\/jobs\/(\w+)\/cancel$/);
      if (cancel && init?.method === "POST") {
        posts.push(path);
        return json({ ...job(cancel[1]!, "running"), cancel_requested: true }, 202);
      }
      if (path === `/trips/${TRIP}/generate` && init?.method === "POST") {
        posts.push(path);
        return generate.clone();
      }
      if (path === `/trips/${TRIP}`) return json(trip(tripOver));
      return json({ error: { code: "not_found", message: "Not found." } }, 404);
    }),
  );
  return posts;
}

function renderAt(path: string, element = <PlanningPage />) {
  const router = createMemoryRouter(
    [
      { path: "/trips/:tripId/planning/:jobId", element },
      { path: "/trips/:tripId/review", element: <p>Review page</p> },
      { path: "/dashboard", element: <p>Dashboard</p> },
      { path: "/card", element },
    ],
    { initialEntries: [path] },
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

const rows = () =>
  within(screen.getByRole("list", { name: "Planning stages" }))
    .getAllByRole("listitem")
    .map((li) => li.textContent);

afterEach(() => vi.unstubAllGlobals());

describe("Planning screen (T-126, S6, PLAN-07)", () => {
  it("shows each stage only when its started event arrives, with the worker's own words", async () => {
    const live = liveStream();
    fakeApi({ streams: { [JOB]: live.body } });
    renderAt(`/trips/${TRIP}/planning/${JOB}`);

    expect(await screen.findByText("Planning your trip to Jaipur")).toBeInTheDocument();
    expect(screen.getByText("Waiting for the planner to start…")).toBeInTheDocument();

    live.send(ev(1, "job.queued", "Queued: planning your trip"));
    live.send(ev(2, "job.started", "Planning started"));
    live.send(ev(3, "node.started", "Reading your trip", "load_context"));
    expect(await screen.findByText("Reading your trip")).toBeInTheDocument();
    expect(rows()).toEqual(["In progress: Reading your trip"]);
    expect(screen.queryByText("Finding places that match your interests")).toBeNull();

    live.send(ev(4, "node.completed", "Planning 3 days in Jaipur", "load_context"));
    live.send(ev(5, "node.started", "Finding places that match your interests", "research_places"));
    expect(await screen.findByText("Finding places that match your interests")).toBeInTheDocument();
    expect(rows()).toEqual([
      "Done: Reading your tripPlanning 3 days in Jaipur",
      "In progress: Finding places that match your interests",
    ]);
    // One polite update per completed stage.
    expect(screen.getByRole("status")).toHaveTextContent("Planning 3 days in Jaipur");
    expect(screen.getByText("Planning started")).toBeInTheDocument();
  });

  it("links to the review once the plan is ready", async () => {
    const live = liveStream();
    fakeApi({ streams: { [JOB]: live.body }, jobs: { [JOB]: job(JOB, "succeeded") } });
    const router = renderAt(`/trips/${TRIP}/planning/${JOB}`);

    live.send(ev(1, "node.started", "Calculating budget and routes", "save_version"));
    live.send(ev(2, "node.completed", "Itinerary ready for review", "save_version"));
    live.send(ev(3, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" }));

    fireEvent.click(await screen.findByRole("link", { name: "Review your plan" }));
    expect(await screen.findByText("Review page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/trips/${TRIP}/review`);
  });

  it("shows the finished job's model calls, tokens and time, collapsed (T-403, PLAT-04)", async () => {
    const live = liveStream();
    const at = "2027-01-03T10:00:30Z";
    const call = { node: "planner", provider: "ollama", model: "qwen2.5:7b-instruct", at };
    fakeApi({
      streams: { [JOB]: live.body },
      jobs: { [JOB]: job(JOB, "succeeded") },
      llmCalls: {
        [JOB]: {
          job_id: JOB,
          calls: [
            { ...call, kind: "generate", attempt: 1, input_tokens: 1800, output_tokens: 600, latency_ms: 21_000, outcome: "invalid_output" },
            { ...call, kind: "repair", attempt: 1, input_tokens: 600, output_tokens: 150, latency_ms: 7_000, outcome: "ok" },
          ],
          summary: {
            calls: 2,
            answered: 2,
            outcomes: { invalid_output: 1, ok: 1 },
            input_tokens: 2400,
            output_tokens: 750,
            calls_without_tokens: 0,
            latency_ms: 28_000,
            latency_p50_ms: 7_000,
            latency_p95_ms: 21_000,
          },
        },
      },
    });
    renderAt(`/trips/${TRIP}/planning/${JOB}`);
    expect(await screen.findByText("Planning your trip to Jaipur")).toBeInTheDocument();
    expect(screen.queryByText(/^Model calls:/)).toBeNull(); // nothing to show while it runs

    live.send(ev(1, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" }));
    const summary = await screen.findByText("Model calls: 2 calls · 2,400 tokens in, 750 out · 28.0 s");
    const details = summary.closest("details")!;
    expect(details.open).toBe(false);
    fireEvent.click(summary);
    const table = within(details).getByRole("table", { name: "Each call to the planner's model" });
    expect(
      within(table)
        .getAllByRole("row")
        .map((r) => r.textContent),
    ).toEqual([
      "CallResultTokens inTokens outTime",
      "Attempt 1, answerDidn't fit the plan's format1,80060021.0 s",
      "Attempt 1, repairValid answer6001507.0 s",
    ]);
    expect(within(details).getByText("Model: qwen2.5:7b-instruct (ollama)")).toBeInTheDocument();
  });

  it("says quietly when the model calls can't be read", async () => {
    const live = liveStream();
    fakeApi({ streams: { [JOB]: live.body }, jobs: { [JOB]: job(JOB, "succeeded") } });
    renderAt(`/trips/${TRIP}/planning/${JOB}`);
    live.send(ev(1, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" }));
    expect(await screen.findByText("Model call details aren't available right now.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review your plan" })).toBeInTheDocument();
  });

  it("shows a failed stage's reason and retries with a new job", async () => {
    const failed = liveStream();
    const retried = liveStream();
    const error = { code: "places_unavailable", message: "Place data is unavailable right now. Try again in a few minutes." };
    const posts = fakeApi({ streams: { [JOB]: failed.body, j2: retried.body }, jobs: { [JOB]: job(JOB, "failed", error) } });
    const router = renderAt(`/trips/${TRIP}/planning/${JOB}`);

    failed.send(ev(1, "node.started", "Finding places that match your interests", "research_places"));
    failed.send(ev(2, "node.failed", error.message, "research_places", { code: error.code }));
    failed.send(ev(3, "job.failed", error.message, null, { code: error.code }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(error.message);
    expect(rows()).toEqual([`Failed: Finding places that match your interests${error.message}`]);

    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));

    await vi.waitFor(() => expect(router.state.location.pathname).toBe(`/trips/${TRIP}/planning/j2`));
    expect(posts).toEqual([`/trips/${TRIP}/generate`]);
    retried.send(ev(1, "node.started", "Reading your trip", "load_context"));
    expect(await screen.findByText("Reading your trip")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull(); // the new job's progress starts fresh
  });

  it("stops planning after the current step, then offers to plan again (T-208, PLAN-10)", async () => {
    const live = liveStream();
    const posts = fakeApi({ streams: { [JOB]: live.body }, jobs: { [JOB]: job(JOB, "cancelled") } });
    renderAt(`/trips/${TRIP}/planning/${JOB}`);
    live.send(ev(1, "node.started", "Finding places that match your interests", "research_places"));

    fireEvent.click(await screen.findByRole("button", { name: "Stop planning" }));

    expect(await screen.findByText("Stopping after the current step…")).toBeInTheDocument();
    expect(posts).toEqual([`/jobs/${JOB}/cancel`]);
    live.send(ev(2, "job.cancelled", "Planning cancelled"));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Planning cancelled");
    expect(within(alert).getByRole("button", { name: "Plan again" })).toBeInTheDocument();
    expect(within(alert).getByRole("link", { name: "Back to the trip" })).toHaveAttribute("href", `/trips/${TRIP}`);
    expect(screen.queryByRole("button", { name: "Stop planning" })).toBeNull();
  });

  it("offers no retry when trying again can't help", async () => {
    const live = liveStream();
    const error = { code: "trip_invalid", message: "This trip's dates have passed." };
    fakeApi({ streams: { [JOB]: live.body }, jobs: { [JOB]: job(JOB, "failed", error) } });
    renderAt(`/trips/${TRIP}/planning/${JOB}`);

    live.send(ev(1, "job.failed", error.message, null, { code: error.code }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).queryByRole("button", { name: "Try again" })).toBeNull();
    expect(within(alert).getByRole("link", { name: "Back to your trips" })).toBeInTheDocument();
  });

  it("explains a job that can't be found", async () => {
    fakeApi({});
    renderAt(`/trips/${TRIP}/planning/missing`);
    expect(await screen.findByText("We couldn't find this plan's progress")).toBeInTheDocument();
  });
});

describe("Starting a plan from the dashboard (T-126)", () => {
  it("plans a draft trip and opens its planning screen", async () => {
    const posts = fakeApi({ streams: { j2: liveStream().body } });
    const router = renderAt("/card", <TripCard trip={trip({ status: "draft", active_job_id: null })} />);

    fireEvent.click(screen.getByRole("button", { name: "Plan the trip to Jaipur" }));

    await vi.waitFor(() => expect(router.state.location.pathname).toBe(`/trips/${TRIP}/planning/j2`));
    expect(posts).toEqual([`/trips/${TRIP}/generate`]);
  });

  it("follows the running job when the trip is already being planned", async () => {
    fakeApi({
      generate: json({ error: { code: "job_active", message: "This trip is already being planned.", details: { job_id: "j9" } } }, 409),
    });
    const router = renderAt("/card", <TripCard trip={trip({ status: "draft", active_job_id: null })} />);

    fireEvent.click(screen.getByRole("button", { name: "Plan the trip to Jaipur" }));

    await vi.waitFor(() => expect(router.state.location.pathname).toBe(`/trips/${TRIP}/planning/j9`));
  });

  it("links a trip being planned to its progress", () => {
    fakeApi({});
    renderAt("/card", <TripCard trip={trip()} />);
    expect(screen.getByRole("link", { name: "See planning progress for Jaipur" })).toHaveAttribute(
      "href",
      `/trips/${TRIP}/planning/${JOB}`,
    );
    expect(screen.queryByRole("button", { name: /Plan the trip/ })).toBeNull();
  });

  it("offers no plan button where planning isn't possible", () => {
    fakeApi({});
    renderAt("/card", <TripCard trip={trip({ status: "draft", active_job_id: null, destination: { ...trip().destination, tier: "insufficient" } })} />);
    expect(screen.queryByRole("button", { name: /Plan the trip/ })).toBeNull();
  });
});
