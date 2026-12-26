import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { sourceLabel } from "@/design-system/honest-data/source";
import { TooltipProvider } from "@/design-system/primitives/tooltip";
import { TripCard } from "@/features/trips/TripCard";
import type { Activity, Day, FactWeather, Leg, SourceRef, VersionRead } from "@/lib/api/generated";
import { minutes, money } from "@/lib/format";
import { GOLDEN, goldenVersion, jaipurTrip, type GoldenName } from "@/test/fixtures";

import { ActivityCard } from "./ActivityCard";
import { BudgetMeter } from "./BudgetMeter";
import { DaySection } from "./DaySection";
import { ItineraryWorkspace } from "./ItineraryWorkspace";
import { TravelLeg } from "./TravelLeg";
import { TripPage } from "./TripPage";
import { WeatherStrip } from "./WeatherStrip";

const withTooltips = (node: ReactNode) => render(<TooltipProvider>{node}</TooltipProvider>);

const proposed = () => goldenVersion("jaipur_proposed");
const activity = (version: VersionRead, id: string): Activity =>
  version.days.flatMap((d) => d.slots).find((a) => a.id === id)!;

/** How many {value, source} fields the version shows: one badge each (ITIN-01, ITIN-11). */
function factCount(version: VersionRead): number {
  let n = version.budget?.source ? 1 : 0;
  for (const day of version.days) {
    n += (day.title.value ? 1 : 0) + 1 + (day.notes?.length ?? 0); // title, weather, notes
    for (const a of day.slots) {
      n += 3 + (a.why.value ? 1 : 0) + (a.leg_from_previous ? 2 : 0); // duration, name, cost, why, leg
    }
  }
  return n;
}

const card = (name: string) => screen.getByRole("article", { name });

describe.each(GOLDEN)("the workspace renders the golden fixture %s (T-127)", (name: GoldenName) => {
  const version = goldenVersion(name);

  it("shows every day with Morning, Afternoon and Evening, and every stop in its slot", () => {
    withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={version} />);

    expect(screen.getByRole("heading", { level: 1, name: "Jaipur" })).toBeInTheDocument();
    const days = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(days).toEqual(["Day 1· Wed, Feb 10", "Day 2· Thu, Feb 11", "Day 3· Fri, Feb 12"]);

    for (const day of version.days) {
      const section = within(document.getElementById(`day-${day.day}`)!);
      expect(section.getByText(day.title.value!)).toBeInTheDocument();
      for (const slot of ["Morning", "Afternoon", "Evening"]) {
        expect(section.getByRole("group", { name: slot })).toBeInTheDocument();
      }
      for (const a of day.slots) {
        const slot = { morning: "Morning", afternoon: "Afternoon", evening: "Evening" }[a.slot];
        expect(within(section.getByRole("group", { name: slot })).getByRole("article", { name: a.place.name.value! }))
          .toBeInTheDocument();
      }
    }
  });

  it("shows each stop's time, duration, cost, location and why (ITIN-01)", () => {
    withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={version} />);

    for (const a of version.days.flatMap((d) => d.slots)) {
      const c = within(card(a.place.name.value!));
      expect(c.getByText(a.start)).toBeInTheDocument();
      expect(c.getByText(minutes(a.duration_min.value!))).toBeInTheDocument();
      if (a.cost.value) expect(c.getByText(money(a.cost.value.typical_minor, a.cost.value.currency))).toBeInTheDocument();
      else expect(c.getByRole("button", { name: /^Unavailable: / })).toBeInTheDocument();
      expect(c.getByText(a.why.value!)).toBeInTheDocument();
      expect(c.getByText(`Because you like ${a.why.tag}`)).toBeInTheDocument();
    }
  });

  it("gives every value its source badge, or its unavailable state (ITIN-11)", () => {
    const { container } = withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={version} />);
    // T-133: a missing value is one Unavailable carrying its own source, not a value plus a badge.
    expect(container.querySelectorAll("[data-source], [data-unavailable]")).toHaveLength(factCount(version));
  });

  it("opens external links in a new tab, labelled as external (ITIN-09)", () => {
    withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={version} />);
    const links = screen.getAllByRole("link", { name: /external site/ });
    const stops = version.days.flatMap((d) => d.slots).length;
    const forecasts = version.days.filter((d) => d.weather.value && d.weather.source.name === "Open-Meteo").length;
    expect(links).toHaveLength(stops + forecasts); // each stop's OSM page, each day's weather credit
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(link).toHaveTextContent("external site");
    }
    const named = (name: string) => links.filter((l) => l.getAttribute("aria-label") === `${name} (external site, opens in a new tab)`);
    expect(named("OpenStreetMap")).toHaveLength(stops);
    expect(named("Weather data by Open-Meteo.com")).toHaveLength(forecasts);
  });
});

describe("honest data on the workspace", () => {
  it("shows a missing cost as Unavailable, with its reason on focus, never a zero", async () => {
    withTooltips(<ActivityCard activity={activity(proposed(), "act_02")} />);

    const value = screen.getByRole("button", { name: "Unavailable: No entry-fee data for this place" });
    expect(value).toHaveTextContent("— Unavailable");
    expect(screen.queryByText(/₹0/)).toBeNull();
    fireEvent.focus(value);
    expect((await screen.findAllByText("No entry-fee data for this place"))[0]).toBeInTheDocument();
  });

  it("orders a day by slot and names where a leg starts when it isn't the stop before", () => {
    const day = goldenVersion("jaipur_needs_review").days[1]!; // City Palace (evening) listed first
    withTooltips(<DaySection day={day} />);

    const names = screen.getAllByRole("article").map((a) => a.getAttribute("aria-labelledby"));
    expect(names).toEqual(["act_04-name", "act_03-name"]); // Hawa Mahal (morning), then City Palace
    expect(screen.getByText("drive from City Palace")).toBeInTheDocument();
  });

  it("says when the weather is unavailable", () => {
    withTooltips(<WeatherStrip weather={goldenVersion("jaipur_needs_review").days[2]!.weather} />);
    expect(screen.getByText(/^Weather/)).toHaveTextContent("Weather — Unavailable");
    expect(screen.getByRole("button", { name: /^Unavailable: / })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Source: Unavailable" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument(); // no data shown, so no credit
  });

  it("credits Open-Meteo with a link next to its weather (ADR 0008, CC BY 4.0)", () => {
    withTooltips(<WeatherStrip weather={proposed().days[0]!.weather} />);
    const credit = screen.getByRole("link", { name: /^Weather data by Open-Meteo\.com/ });
    expect(credit).toHaveAttribute("href", "https://open-meteo.com/");
    expect(credit).toHaveTextContent("Weather data by Open-Meteo.com");
  });

  it("puts the trip's budget, range and completeness note in the header", () => {
    const version = proposed();
    withTooltips(<BudgetMeter budget={version.budget} trip={jaipurTrip()} />);
    expect(screen.getByText("₹36,850")).toBeInTheDocument();
    expect(screen.getByText("₹27,940")).toBeInTheDocument();
    expect(screen.getByText("₹47,410")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Share of your budget" })).toHaveAttribute("aria-valuenow", "74");
    expect(screen.getByText("2 items have unknown costs")).toBeInTheDocument();
  });

  it("shows a Map-only plan's cost as unavailable", () => {
    withTooltips(<BudgetMeter budget={null} trip={jaipurTrip()} />);
    expect(screen.getByText("Unavailable", { exact: false })).toBeInTheDocument();
    expect(screen.queryByRole("meter")).toBeNull();
  });
});

describe("source badge labels (§14 states)", () => {
  const ref = (over: Partial<SourceRef>): SourceRef => ({ type: "osm", name: "OpenStreetMap", status: "verified", ...over });
  it.each<[Partial<SourceRef>, string]>([
    [{}, "OpenStreetMap"],
    [{ type: "curated", name: "Curated durations", status: "estimated", reviewed_at: "2026-12-20" }, "Estimate · Dec 2026"],
    [{ type: "cost_index", name: "Cost index", status: "estimated" }, "Estimate"],
    [{ type: "api_live", name: "Open-Meteo", status: "forecast" }, "Forecast"],
    [{ type: "api_live", name: "Open-Meteo", status: "historical" }, "Typical for these dates"],
    [{ type: "derived", name: "Calculated by Travelmet", status: "estimated" }, "Calculated"],
    [{ type: "user_input", name: "You", status: "estimated" }, "Your estimate"],
    [{ type: "llm_generated", name: "Planner", status: "estimated" }, "AI-written"],
    [{ type: "unavailable", name: "No source", status: "unavailable", reason: "no_fee_data" }, "Unavailable"],
  ])("%o → %s", (over, text) => {
    expect(sourceLabel(ref(over)).text).toBe(text);
  });
});

describe("snapshots (T-127)", () => {
  const leg = (over: Partial<Leg> = {}): Leg => ({ ...activity(proposed(), "act_02").leg_from_previous!, ...over });
  const weather = (over: Partial<FactWeather>): FactWeather => ({ ...proposed().days[0]!.weather, ...over });

  it("ActivityCard with a cost", () => {
    expect(withTooltips(<ActivityCard activity={activity(proposed(), "act_01")} />).asFragment()).toMatchSnapshot();
  });

  it("ActivityCard with an unavailable cost", () => {
    expect(withTooltips(<ActivityCard activity={activity(proposed(), "act_02")} />).asFragment()).toMatchSnapshot();
  });

  it("TravelLeg from OSRM", () => {
    expect(withTooltips(<TravelLeg leg={leg()} />).asFragment()).toMatchSnapshot();
  });

  it("TravelLeg as a straight-line estimate", () => {
    const approximate: SourceRef = {
      type: "derived",
      name: "Straight-line estimate",
      status: "estimated",
      confidence: "low",
      reason: "routing_unavailable",
    };
    const walk = leg({ mode: "walk", km: { value: 0.9, source: approximate } });
    const { asFragment } = withTooltips(<TravelLeg leg={walk} />);
    expect(screen.getByText("approximate")).toBeInTheDocument();
    expect(asFragment()).toMatchSnapshot();
  });

  it.each<[string, Partial<FactWeather>]>([
    ["a forecast", {}],
    [
      "typical for these dates",
      { source: { type: "api_live", name: "Open-Meteo", status: "historical" }, value: { t_max_c: 24.4, t_min_c: 9.6, rain_prob: null } },
    ],
    ["unavailable", { value: null, source: { type: "unavailable", name: "Weather", status: "unavailable", reason: "no_data" } }],
  ])("WeatherStrip: %s", (_, over) => {
    expect(withTooltips(<WeatherStrip weather={weather(over)} />).asFragment()).toMatchSnapshot();
  });

  it("DaySection: day 1 of the proposed plan", () => {
    const day: Day = proposed().days[0]!;
    expect(withTooltips(<DaySection day={day} />).asFragment()).toMatchSnapshot();
  });

  it("BudgetMeter", () => {
    expect(withTooltips(<BudgetMeter budget={proposed().budget} trip={jaipurTrip()} />).asFragment()).toMatchSnapshot();
  });
});

// --- The trip page (S8) ------------------------------------------------------------------

function fakeApi(trip = jaipurTrip(), versions: Record<string, VersionRead> = { v1: proposed() }) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const path = url.replace("/api/v1", "");
      const version = path.match(/^\/versions\/(\w+)$/);
      const body =
        path === `/trips/${trip.id}`
          ? trip
          : version && versions[version[1]!]
            ? versions[version[1]!]
            : { error: { code: "not_found", message: "Not found." } };
      const status = "error" in (body as object) ? 404 : 200;
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }),
  );
}

function renderAt(path: string, element: ReactNode = <TripPage />) {
  const router = createMemoryRouter(
    [
      { path: "/trips/:tripId", element },
      { path: "/trips/:tripId/review", element: <p>Review page</p> },
      { path: "/card", element },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("trip page (S8)", () => {
  it("shows the approved version and offers the newer plan under review", async () => {
    const approved = goldenVersion("jaipur_proposed", {
      id: "v1",
      status: "approved",
      review: { decision: "approve", decided_at: "2027-01-04T09:00:00Z" } as VersionRead["review"],
    });
    fakeApi(jaipurTrip({ status: "in_review", current_version_id: "v2", approved_version_id: "v1" }), { v1: approved });
    renderAt("/trips/t1");

    expect(await screen.findByRole("heading", { level: 1, name: "Jaipur" })).toBeInTheDocument();
    expect(screen.getByText("Approved")).toBeInTheDocument();
    expect(screen.getByText("A new plan is waiting for your review.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review plan" })).toHaveAttribute("href", "/trips/t1/review");
  });

  it("offers to plan a draft trip with no itinerary yet", async () => {
    fakeApi(jaipurTrip({ status: "draft", current_version_id: null, approved_version_id: null }));
    renderAt("/trips/t1");
    expect(await screen.findByText("No plan yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Plan the trip to Jaipur" })).toBeInTheDocument();
  });

  it("says when the trip can't be found", async () => {
    fakeApi();
    renderAt("/trips/nope");
    expect(await screen.findByText("We couldn't find this trip")).toBeInTheDocument();
  });

  it("is linked from an approved trip's card", () => {
    fakeApi();
    renderAt("/card", <TripCard trip={jaipurTrip()} />);
    expect(screen.getByRole("link", { name: "Open the itinerary for Jaipur" })).toHaveAttribute("href", "/trips/t1");
  });
});
