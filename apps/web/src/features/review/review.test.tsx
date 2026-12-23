import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TripCard } from "@/features/trips/TripCard";
import type { Issue, Job, JobEvent, Trip, VersionRead } from "@/lib/api/generated";

import { TripReviewPage } from "./TripReviewPage";

const TRIP_ID = "t1";
const VERSION_ID = "v1";
const JOB_ID = "j1";

function trip(over: Partial<Trip> = {}): Trip {
  return {
    id: TRIP_ID,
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
    status: "in_review",
    group: "in_review",
    current_version_id: VERSION_ID,
    approved_version_id: null,
    out_of_date: false,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...over,
  };
}

const SOURCE = { type: "curated", name: "Travelmet", status: "verified" };

/** Only what the review page reads; the full shape is the API's golden fixtures. */
function version(status: VersionRead["status"], issues: Issue[] = []): VersionRead {
  const day = (n: number, title: string, stops: [string, string][]) => ({
    day: n,
    date: `2027-01-1${n - 1}`,
    title: { value: title, source: SOURCE },
    slots: stops.map(([start, name], i) => ({ id: `act_${n}${i}`, start, place: { name: { value: name } } })),
  });
  return {
    id: VERSION_ID,
    trip_id: TRIP_ID,
    user_id: "u1",
    version: 1,
    status,
    issues,
    budget: null,
    days: [
      day(1, "Old city", [
        ["09:00", "City Palace"],
        ["14:00", "Hawa Mahal"],
      ]),
      day(2, "Forts", [["09:30", "Amber Fort"]]),
    ] as unknown as VersionRead["days"],
  };
}

const CLOSED: Issue = {
  check: "opening_hours",
  severity: "critical",
  day: 2,
  message: "Amber Fort is closed at this time on Saturday.",
};
const LONG_WALK: Issue = { check: "excessive_travel", severity: "warning", day: 1, message: "A long walk." };

function event(type: JobEvent["type"], message: string, seq: number): JobEvent {
  return { job_id: JOB_ID, seq, type, message, node: null, data: {}, at: "2027-01-04T09:00:00Z" };
}

function job(status: Job["status"], over: Partial<Job> = {}): Job {
  return {
    id: JOB_ID,
    trip_id: TRIP_ID,
    type: "resume_review",
    status,
    attempts: 1,
    error: null,
    result: null,
    events: [event("job.queued", "Queued: approving your plan", 1)],
    created_at: "2027-01-04T09:00:00Z",
    started_at: null,
    finished_at: null,
    updated_at: "2027-01-04T09:00:00Z",
    ...over,
  };
}

const done = (message: string) =>
  job("succeeded", { events: [event("job.started", "Recording your decision", 2), event("job.succeeded", message, 3)] });

interface Reply {
  status: number;
  body: unknown;
}

/** A tiny backend: the trip, its version, the review POST and the job's replies in turn. */
function fakeApi({
  status = "proposed",
  issues = [],
  review = { status: 202, body: { job_id: JOB_ID } },
  jobs = [],
  after,
}: {
  status?: VersionRead["status"];
  issues?: Issue[];
  review?: Reply;
  jobs?: Job[];
  after?: VersionRead["status"];
}) {
  const posted: unknown[] = [];
  let current = version(status, issues);
  let polls = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace("/api/v1", "");
      let reply: Reply = { status: 404, body: { error: { code: "not_found", message: "Not found." } } };
      if (path === `/trips/${TRIP_ID}`) reply = { status: 200, body: trip() };
      else if (path === `/versions/${VERSION_ID}`) reply = { status: 200, body: current };
      else if (path === `/versions/${VERSION_ID}/review` && init?.method === "POST") {
        posted.push(JSON.parse(String(init.body)));
        reply = review;
      } else if (path === `/jobs/${JOB_ID}`) {
        const next = jobs[Math.min(polls++, jobs.length - 1)]!;
        if (next.status === "succeeded" && after) current = version(after, issues);
        reply = { status: 200, body: next };
      }
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return posted;
}

function renderPage() {
  const router = createMemoryRouter([{ path: "/trips/:tripId/review", element: <TripReviewPage /> }], {
    initialEntries: [`/trips/${TRIP_ID}/review`],
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

const button = (name: string) => screen.queryByRole("button", { name });
const liveRegion = () => screen.getByRole("status");

afterEach(() => vi.unstubAllGlobals());

describe("Review bar (T-130, S7, ITIN-03)", () => {
  it("approves a plan and shows the outcome from the resume job's events", async () => {
    const posted = fakeApi({ jobs: [job("running"), done("Plan approved")], after: "approved" });
    renderPage();

    expect(await screen.findByText("City Palace")).toBeInTheDocument();
    expect(screen.getByText("Ready for review")).toBeInTheDocument();
    fireEvent.click(button("Approve")!);

    expect(await screen.findByText("Approving your plan…")).toBeInTheDocument();
    expect(await screen.findByText("Plan approved", {}, { timeout: 3000 })).toBeInTheDocument();
    expect(posted).toEqual([{ decision: "approve", acknowledge_issues: false }]);
    expect(await screen.findByText("Approved")).toBeInTheDocument(); // the version, read again
    expect(button("Approve")).toBeNull();
    expect(button("Reject")).toBeNull();
  });

  it("rejects a plan and shows the outcome", async () => {
    const posted = fakeApi({ jobs: [done("Plan rejected")], after: "rejected" });
    renderPage();

    fireEvent.click((await screen.findByRole("button", { name: "Reject" }))!);

    expect(await screen.findByText("Plan rejected")).toBeInTheDocument();
    expect(posted).toEqual([{ decision: "reject", acknowledge_issues: false }]);
    expect(await screen.findByText("Rejected")).toBeInTheDocument();
  });

  it("lists the issues of a needs_review plan and approves only once they are acknowledged", async () => {
    const posted = fakeApi({ status: "needs_review", issues: [LONG_WALK, CLOSED], jobs: [done("Plan approved")] });
    renderPage();

    const panel = within(await screen.findByRole("region", { name: "This plan needs your review" }));
    expect(panel.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Day 2: Amber Fort is closed at this time on Saturday.", // critical first
      "Day 1: A long walk.",
    ]);
    expect(button("Approve")).toBeDisabled();
    expect(button("Reject")).toBeEnabled();

    fireEvent.click(screen.getByRole("checkbox", { name: "I understand these issues" }));
    expect(button("Approve")).toBeEnabled();
    fireEvent.click(button("Approve")!);

    expect(await screen.findByText("Plan approved")).toBeInTheDocument();
    expect(posted).toEqual([{ decision: "approve", acknowledge_issues: true }]);
  });

  it("rejects a needs_review plan without the acknowledgement", async () => {
    const posted = fakeApi({ status: "needs_review", issues: [CLOSED], jobs: [done("Plan rejected")] });
    renderPage();

    fireEvent.click((await screen.findByRole("button", { name: "Reject" }))!);

    expect(await screen.findByText("Plan rejected")).toBeInTheDocument();
    expect(posted).toEqual([{ decision: "reject", acknowledge_issues: false }]);
  });

  it("shows why the server refused, and lets the user try again", async () => {
    fakeApi({
      review: {
        status: 409,
        body: { error: { code: "job_active", message: "A job is already running for this trip.", details: {} } },
      },
    });
    renderPage();

    fireEvent.click((await screen.findByRole("button", { name: "Approve" }))!);

    expect(await screen.findByRole("alert")).toHaveTextContent("A job is already running for this trip.");
    expect(button("Approve")).toBeEnabled();
  });

  it("shows a failed review job's message and keeps the buttons", async () => {
    const failed = job("failed", {
      error: { code: "version_not_reviewable", message: "This plan can't be reviewed now." },
    });
    fakeApi({ jobs: [failed] });
    renderPage();

    fireEvent.click((await screen.findByRole("button", { name: "Approve" }))!);

    expect(await screen.findByRole("alert")).toHaveTextContent("This plan can't be reviewed now.");
    expect(button("Approve")).toBeEnabled();
    expect(button("Reject")).toBeEnabled();
  });

  it("shows a decided plan's outcome with no buttons", async () => {
    fakeApi({ status: "approved" });
    renderPage();

    expect(await screen.findByText("You approved this plan.")).toBeInTheDocument();
    expect(liveRegion()).toHaveTextContent("You approved this plan.");
    expect(button("Approve")).toBeNull();
  });

  it("says when the trip has no plan yet", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(trip({ current_version_id: null })), { status: 200 })),
    );
    renderPage();
    expect(await screen.findByText("No plan to review yet")).toBeInTheDocument();
  });
});

describe("TripCard review link (T-130)", () => {
  function renderCard(t: Trip) {
    const router = createMemoryRouter([{ path: "/", element: <TripCard trip={t} /> }]);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    expect(screen.getByRole("heading", { name: "Jaipur" })).toBeInTheDocument(); // the card rendered
  }

  it("links a trip in review to its review page", () => {
    renderCard(trip());
    expect(screen.getByRole("link", { name: "Review the plan for Jaipur" })).toHaveAttribute(
      "href",
      `/trips/${TRIP_ID}/review`,
    );
  });

  it("shows no review link for other trips", () => {
    renderCard(trip({ status: "draft", group: "upcoming", current_version_id: null }));
    expect(screen.queryByRole("link", { name: /Review the plan/ })).toBeNull();
  });
});
