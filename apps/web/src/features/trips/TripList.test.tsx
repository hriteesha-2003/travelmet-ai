import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Trip } from "@/lib/api/generated";

import { tripBudget, tripDates } from "./trip-format";
import { TripList } from "./TripList";

// Hand-made trips shaped like the API's; the server decides each one's group (T-109).
function trip(id: string, over: Partial<Trip> & { name?: string } = {}): Trip {
  const { name = id, ...rest } = over;
  return {
    id,
    destination: {
      slug: null,
      name,
      region: "Rajasthan",
      country: "India",
      country_code: "IN",
      lat: 26.9,
      lon: 75.8,
      osm_id: null,
      tz: "Asia/Kolkata",
      tier: "unchecked",
      source: { type: "api_live", name: "Photon", status: "verified" },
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
    status: "draft",
    group: "upcoming",
    current_version_id: null,
    approved_version_id: null,
    out_of_date: false,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...rest,
  };
}

type Pages = Record<string, { status: number; body: unknown }>;

/** Replies keyed by "group" or "group@cursor". */
function fakeApi(pages: Pages) {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      urls.push(url);
      const q = new URL(url, "http://x").searchParams;
      const key = q.get("cursor") ? `${q.get("group")}@${q.get("cursor")}` : String(q.get("group"));
      const reply = pages[key] ?? { status: 200, body: { items: [], next_cursor: null } };
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return urls;
}

const page = (items: Trip[], next_cursor: string | null = null) => ({ status: 200, body: { items, next_cursor } });

function renderList() {
  const router = createMemoryRouter(
    [
      { path: "/dashboard", element: <TripList /> },
      { path: "/trips/new", element: <p>Create trip page</p> },
    ],
    { initialEntries: ["/dashboard"] },
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

/** Radix tabs switch on mouse down. */
const openTab = (name: string) => fireEvent.mouseDown(screen.getByRole("tab", { name }), { button: 0 });
const names = () => screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);

afterEach(() => vi.unstubAllGlobals());

describe("Dashboard trip list (T-111)", () => {
  it("shows each group's trips under its own tab, loading a tab only when opened", async () => {
    const urls = fakeApi({
      upcoming: page([
        trip("a", { name: "Jaipur" }),
        trip("b", { name: "Kolkata", status: "approved" }),
      ]),
      in_review: page([trip("c", { name: "Singapore", status: "in_review", group: "in_review" })]),
      past: page([trip("d", { name: "Agra", group: "past", start_date: "2026-11-01", end_date: "2026-11-02", days: 2 })]),
    });
    renderList();

    expect(await screen.findByText("Jaipur")).toBeInTheDocument();
    expect(names()).toEqual(["Jaipur", "Kolkata"]);
    expect(urls).toEqual(["/api/v1/trips?group=upcoming&limit=20"]);

    openTab("In review");
    expect(await screen.findByText("Singapore")).toBeInTheDocument();
    expect(names()).toEqual(["Singapore"]);

    openTab("Past");
    expect(await screen.findByText("Agra")).toBeInTheDocument();
    expect(names()).toEqual(["Agra"]);
    expect(urls).toEqual([
      "/api/v1/trips?group=upcoming&limit=20",
      "/api/v1/trips?group=in_review&limit=20",
      "/api/v1/trips?group=past&limit=20",
    ]);
  });

  it("shows status, dates, travellers, budget and coverage on each card", async () => {
    fakeApi({ upcoming: page([trip("a", { name: "Jaipur", travellers: 1, status: "approved" })]) });
    renderList();

    const card = within((await screen.findByText("Jaipur")).closest("article")!);
    expect(card.getByText("Approved")).toBeInTheDocument();
    expect(card.getByText("Rajasthan, India")).toBeInTheDocument();
    expect(card.getByText(tripDates({ start_date: "2027-01-10", end_date: "2027-01-12" }))).toBeInTheDocument();
    expect(card.getByText("· 3 days")).toBeInTheDocument();
    expect(card.getByText("1 traveller")).toBeInTheDocument();
    expect(card.getByText(tripBudget({ budget: { amount_minor: 2_500_000, currency: "INR" } }))).toBeInTheDocument();
    expect(card.getByText("Not curated")).toBeInTheDocument();
  });

  it("loads more trips with the cursor the API returned", async () => {
    const urls = fakeApi({
      upcoming: page([trip("a", { name: "Jaipur" })], "CUR1"),
      "upcoming@CUR1": page([trip("b", { name: "Kolkata" })]),
    });
    renderList();
    await screen.findByText("Jaipur");

    fireEvent.click(screen.getByRole("button", { name: "Show more trips" }));

    expect(await screen.findByText("Kolkata")).toBeInTheDocument();
    expect(names()).toEqual(["Jaipur", "Kolkata"]);
    expect(urls[1]).toBe("/api/v1/trips?group=upcoming&limit=20&cursor=CUR1");
    expect(screen.queryByRole("button", { name: "Show more trips" })).not.toBeInTheDocument();
  });

  it("offers a first trip and suggestions when there are none", async () => {
    fakeApi({});
    const router = renderList();

    expect(await screen.findByText("No upcoming trips")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Plan your first trip" })).toHaveAttribute("href", "/trips/new");
    fireEvent.click(screen.getByRole("link", { name: "Jaipur" }));
    expect(router.state.location.pathname + router.state.location.search).toBe("/trips/new?destination=Jaipur");
  });

  it("explains the other empty tabs", async () => {
    fakeApi({});
    renderList();
    await screen.findByText("No upcoming trips");

    openTab("In review");
    expect(await screen.findByText("Nothing to review")).toBeInTheDocument();
    openTab("Past");
    expect(await screen.findByText("No past trips yet")).toBeInTheDocument();
  });

  it("shows the error with its request id and retries", async () => {
    const error = {
      status: 503,
      body: { error: { code: "db_unavailable", message: "The database is not reachable.", details: {}, request_id: "req-42" } },
    };
    const urls = fakeApi({ upcoming: error });
    renderList();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your trips couldn't be loaded");
    expect(alert).toHaveTextContent("Request ID: req-42");

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("alert");
    expect(urls).toHaveLength(2);
  });
});
