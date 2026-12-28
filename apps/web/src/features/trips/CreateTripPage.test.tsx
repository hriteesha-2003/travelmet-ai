import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { addDays, format } from "date-fns";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DestinationSuggestion } from "@/lib/api/generated";

import { CreateTripPage } from "./CreateTripPage";

// Hand-made search result shaped like the API's, not real Photon output.
const JAIPUR: DestinationSuggestion = {
  name: "Jaipur",
  region: "Rajasthan",
  country: "India",
  country_code: "IN",
  lat: 26.9155,
  lon: 75.819,
  kind: "city",
  osm_id: "R1",
  time_zone: {
    value: "Asia/Kolkata",
    source: { type: "derived", name: "tz", status: "verified" },
  },
  source: { type: "api_live", name: "Photon", status: "verified" },
  coverage: { tier: "unchecked" },
};

type Reply = { status: number; body: unknown };
const json = (status: number, body: unknown) => ({ status, body });

function fakeApi(
  tripReply: Reply = json(201, { id: "t1", destination: { name: "Jaipur" } }),
  coverageReply: Reply = json(503, {
    error: { code: "places_unavailable", message: "Busy" },
  }),
  found: DestinationSuggestion[] = [JAIPUR],
) {
  const posts: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      let reply: Reply = json(404, {});
      if (url.startsWith("/api/v1/destinations/search"))
        reply = json(200, { items: found });
      if (url.startsWith("/api/v1/destinations/coverage"))
        reply = coverageReply;
      if (url === "/api/v1/trips" && init.method === "POST") {
        posts.push(JSON.parse(String(init.body)));
        reply = tripReply;
      }
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return posts;
}

/** Renders S5 and waits for it: it first reads the saved preferences (T-106). */
async function renderPage() {
  const router = createMemoryRouter(
    [
      { path: "/trips/new", element: <CreateTripPage /> },
      { path: "/dashboard", element: <p>Dashboard page</p> },
    ],
    { initialEntries: ["/trips/new"] },
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { level: 1, name: "Plan a trip" });
  return router;
}

const form = () => document.getElementById("create-trip") as HTMLFormElement;
const save = () => act(() => void fireEvent.submit(form()));

async function pickDestination(query = "jaipur", option = "Rajasthan, India") {
  const input = screen.getByLabelText("Destination");
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: query } });
  fireEvent.click(await screen.findByText(option));
}

/** A launch destination as the search returns it: curated, so no coverage call (§8.7). */
const launch = (
  name: string,
  region: string,
  country: string,
  country_code: string,
  lat: number,
  lon: number,
  zone: string,
): DestinationSuggestion => ({
  ...JAIPUR,
  name,
  region,
  country,
  country_code,
  lat,
  lon,
  osm_id: `R-${name}`,
  time_zone: { value: zone, source: { type: "derived", name: "tz", status: "verified" } },
  coverage: { tier: "curated", curated_slug: name.toLowerCase() },
});

/** Opens the calendar and clicks a start and an end day. */
async function pickDates(start: Date, end: Date) {
  fireEvent.click(
    screen.getByRole("button", { name: /Pick start and end dates/ }),
  );
  // Narrow screens (and jsdom) show one month, so page forward until the day appears.
  const day = async (d: Date) => {
    const name = new RegExp(format(d, "MMMM do, yyyy"));
    await screen.findByRole("button", { name: "Go to the Next Month" });
    for (let i = 0; i < 3 && !screen.queryByRole("button", { name }); i++) {
      fireEvent.click(
        screen.getByRole("button", { name: "Go to the Next Month" }),
      );
    }
    return screen.getByRole("button", { name });
  };
  fireEvent.click(await day(start));
  if (end.getTime() !== start.getTime()) fireEvent.click(await day(end)); // one click = a 1-day trip
  fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Create Trip (T-110)", () => {
  it("checks the form before sending and points to the first problem", async () => {
    const posts = fakeApi();
    await renderPage();

    await save();

    expect(screen.getByRole("alert")).toHaveTextContent(
      "5 fields need attention.",
    );
    expect(
      screen.getByText("Choose a destination from the list."),
    ).toBeInTheDocument();
    expect(screen.getByText("Choose your travel dates.")).toBeInTheDocument();
    expect(screen.getByText("Enter your budget.")).toBeInTheDocument();
    expect(screen.getByText("Choose a travel style.")).toBeInTheDocument();
    expect(screen.getByText("Pick at least one interest.")).toBeInTheDocument();
    expect(screen.getByLabelText("Destination")).toHaveFocus();
    expect(posts).toEqual([]);
  });

  it("clears an error as soon as the field is fixed", async () => {
    fakeApi();
    await renderPage();
    await save();

    fireEvent.click(screen.getByRole("radio", { name: /Foodie/ }));

    expect(
      screen.queryByText("Choose a travel style."),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "4 fields need attention.",
    );
  });

  it("sends exactly what the API expects, then goes to the dashboard", async () => {
    const posts = fakeApi();
    const router = await renderPage();
    const start = addDays(new Date(), 20);

    await pickDestination();
    await pickDates(start, addDays(start, 2));
    fireEvent.change(screen.getByLabelText("Starting from (optional)"), {
      target: { value: " Kolkata " },
    });
    fireEvent.click(
      screen.getByRole("button", { name: "Increase Travellers" }),
    );
    fireEvent.change(screen.getByLabelText("Budget for the whole trip"), {
      target: { value: "25,000.50" },
    });
    fireEvent.click(screen.getByRole("radio", { name: /Cultural/ }));
    fireEvent.click(screen.getByRole("button", { name: /History/ }));
    fireEvent.click(screen.getByRole("button", { name: /Food/ }));
    fireEvent.click(screen.getByRole("radio", { name: /Relaxed/ }));
    fireEvent.click(screen.getByRole("radio", { name: /Public transit/ }));
    fireEvent.change(screen.getByLabelText("Notes (optional)"), {
      target: { value: "No early starts." },
    });

    // The summary repeats the inputs and the coverage tier before submit.
    const summary = within(
      screen.getByRole("complementary", { name: "Trip summary" }),
    );
    expect(summary.getByText("Jaipur, Rajasthan, India")).toBeInTheDocument();
    expect(summary.getByText("Not curated")).toBeInTheDocument();
    expect(summary.getByText(/3 days/)).toBeInTheDocument();
    expect(summary.getByText("History, Food")).toBeInTheDocument();

    await save();

    await waitFor(() =>
      expect(router.state.location.pathname).toBe("/dashboard"),
    );
    expect(posts).toEqual([
      {
        destination: JAIPUR,
        origin: "Kolkata",
        start_date: format(start, "yyyy-MM-dd"),
        days: 3,
        travellers: 3,
        budget: { amount_minor: 2_500_050, currency: "INR" },
        style: "cultural",
        interests: ["history", "food"],
        pace: "relaxed",
        stay_tier: "mid_range",
        transport: "public_transit",
        notes: "No early starts.",
      },
    ]);
  }, 15_000); // types through the whole form: slow when the suite runs in parallel

  // AC-02: a 1–7 day trip to each launch destination, its coverage tier shown before saving.
  it.each([
    ["Kolkata", launch("Kolkata", "West Bengal", "India", "IN", 22.5726, 88.3639, "Asia/Kolkata"), "West Bengal, India", 1],
    ["Jaipur", launch("Jaipur", "Rajasthan", "India", "IN", 26.9155, 75.819, "Asia/Kolkata"), "Rajasthan, India", 4],
    ["Singapore", launch("Singapore", "Central", "Singapore", "SG", 1.2903, 103.852, "Asia/Singapore"), "Central, Singapore", 7],
  ])(
    "creates a trip to %s, Curated, for the days chosen (AC-02)",
    async (_, place, option, days) => {
      const posts = fakeApi(json(201, { id: "t1", destination: { name: place.name } }), undefined, [place]);
      const router = await renderPage();
      const start = addDays(new Date(), 20);

      await pickDestination(place.name.toLowerCase(), option);
      await pickDates(start, addDays(start, days - 1));
      fireEvent.change(screen.getByLabelText("Budget for the whole trip"), {
        target: { value: "40000" },
      });
      fireEvent.click(screen.getByRole("radio", { name: /Cultural/ }));
      fireEvent.click(screen.getByRole("button", { name: /History/ }));

      const summary = within(screen.getByRole("complementary", { name: "Trip summary" }));
      expect(summary.getByText(`${place.name}, ${option}`)).toBeInTheDocument();
      expect(summary.getByText("Curated")).toBeInTheDocument();
      expect(summary.getByText(new RegExp(`${days} days?`))).toBeInTheDocument();

      await save();

      await waitFor(() => expect(router.state.location.pathname).toBe("/dashboard"));
      expect(posts).toMatchObject([{ destination: place, days }]);
      const calls = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
      expect(calls.some((url) => url.startsWith("/api/v1/destinations/coverage"))).toBe(false);
    },
    15_000, // types through the form: slow when the suite runs in parallel
  );

  it("shows the API's field errors beside the field", async () => {
    fakeApi(
      json(422, {
        error: {
          code: "validation_error",
          message: "Some fields are invalid.",
          details: {
            fields: [
              {
                loc: ["body", "start_date"],
                msg: "Pick today or a later date.",
                type: "date_in_past",
              },
            ],
          },
          request_id: "r1",
        },
      }),
    );
    const router = await renderPage();
    const start = addDays(new Date(), 20);
    await pickDestination();
    await pickDates(start, start);
    fireEvent.change(screen.getByLabelText("Budget for the whole trip"), {
      target: { value: "9000" },
    });
    fireEvent.click(screen.getByRole("radio", { name: /Outdoors/ }));
    fireEvent.click(screen.getByRole("button", { name: /Nature/ }));

    await save();

    expect(
      await screen.findByText("Pick today or a later date."),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/trips/new");
  });

  it("explains budget typing mistakes", async () => {
    fakeApi();
    await renderPage();
    fireEvent.change(screen.getByLabelText("Budget for the whole trip"), {
      target: { value: "10.555" },
    });

    await save();

    expect(
      screen.getByText("Use at most 2 decimal places."),
    ).toBeInTheDocument();
  });

  it("warns against personal details in notes and counts characters", async () => {
    fakeApi();
    await renderPage();
    fireEvent.change(screen.getByLabelText("Notes (optional)"), {
      target: { value: "abc" },
    });

    expect(
      screen.getByText(/Don't include personal details\. 3\/500/),
    ).toBeInTheDocument();
  });

  it("checks the picked place's map coverage and explains the tier (T-134)", async () => {
    const counts = {
      attractions: 64,
      food: 120,
      radius_m: 10_000,
      retrieved_at: "2026-12-16T08:00:00Z",
      source: { type: "osm", name: "OpenStreetMap", status: "verified" },
    };
    const posts = fakeApi(
      undefined,
      json(200, { tier: "map_only", curated_slug: null, counts }),
    );
    await renderPage();

    await pickDestination();

    expect(await screen.findAllByText("Map-only")).toHaveLength(2); // under the field and in the summary
    expect(
      screen.getByText(
        "64 sights and 120 places to eat on OpenStreetMap within 10 km.",
      ),
    ).toBeInTheDocument();
    const calls = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
    expect(calls).toContain(
      "/api/v1/destinations/coverage?lat=26.9155&lon=75.819&country_code=IN",
    );
    expect(posts).toEqual([]);
  });

  it("says plainly when a place has too little map data", async () => {
    const counts = {
      attractions: 3,
      food: 1,
      radius_m: 10_000,
      retrieved_at: "2026-12-16T08:00:00Z",
      source: { type: "osm", name: "OpenStreetMap", status: "verified" },
    };
    fakeApi(
      undefined,
      json(200, { tier: "insufficient", curated_slug: null, counts }),
    );
    await renderPage();

    await pickDestination();

    expect(await screen.findAllByText("Insufficient")).toHaveLength(2);
    expect(screen.getAllByText(/a plan can't be made for it/)).toHaveLength(2);
    expect(
      screen.getByText(
        "3 sights and 1 place to eat on OpenStreetMap within 10 km.",
      ),
    ).toBeInTheDocument();
  });

  it("keeps an honest 'not checked' when the coverage check fails", async () => {
    fakeApi(); // the coverage endpoint answers 503
    await renderPage();

    await pickDestination();

    await waitFor(() =>
      expect(
        screen.queryByText("Checking map coverage…"),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getAllByText("Not curated")).toHaveLength(2);
    expect(screen.getAllByText(/couldn't be checked yet/)).toHaveLength(2);
  });
});
