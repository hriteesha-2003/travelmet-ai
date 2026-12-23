import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import type { SupportedDestination, Trip } from "@/lib/api/generated";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

import { ItineraryWorkspace } from "./ItineraryWorkspace";
import { TripPage } from "./TripPage";

// T-133: the honest-data components where the workspace and the trip page use them.

const withTooltips = (ui: ReactNode) => render(<TooltipProvider>{ui}</TooltipProvider>);
const day = (n: number) => document.getElementById(`day-${n}`)!;
const tierOf = (trip: Trip, tier: Trip["destination"]["tier"]) => ({ ...trip, destination: { ...trip.destination, tier } });

describe("issue callouts in the workspace (§14, S7)", () => {
  it("puts a day's issue in that day, naming the check", () => {
    withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />);

    const callouts = within(day(2)).getByRole("list", { name: "Checks on day 2" });
    const [meals] = within(callouts).getAllByRole("listitem");
    expect(meals!.firstElementChild).toHaveAttribute("data-severity", "warning");
    expect(meals).toHaveTextContent(/^Warning.*Meals.*Day 2 has no dinner slot/);
    expect(meals).not.toHaveTextContent("Meals · , Day 2"); // the day is the section's heading
    expect(within(day(1)).queryByRole("list", { name: /^Checks on/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Checks on the whole trip" })).not.toBeInTheDocument();
  });

  it("puts trip-wide issues above the days, worst first", () => {
    withTooltips(<ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_needs_review")} />);

    const trip = screen.getByRole("list", { name: "Checks on the whole trip" });
    const [budget] = within(trip).getAllByRole("listitem");
    expect(budget!.firstElementChild).toHaveAttribute("data-severity", "critical");
    expect(budget).toHaveTextContent(/^Critical.*Budget.*over the budget of INR 50,000/);
    // Above the first day, in reading order.
    expect(trip.compareDocumentPosition(day(1)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("the coverage banner (§14, §8.7)", () => {
  it("tops a Map-only itinerary", () => {
    const version = { ...goldenVersion("jaipur_proposed"), budget: null };
    const { container } = withTooltips(<ItineraryWorkspace trip={tierOf(jaipurTrip(), "map_only")} version={version} />);
    expect(container.querySelector("[data-coverage='map_only']")).toHaveTextContent(
      "Prices are unavailable, so the budget can't be estimated.",
    );
  });

  it("isn't shown on a Curated itinerary", () => {
    const { container } = withTooltips(
      <ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />,
    );
    expect(container.querySelector("[data-coverage]")).toBeNull();
  });
});

describe("an Insufficient trip (§8.7)", () => {
  afterEach(() => vi.unstubAllGlobals());

  const SUPPORTED: SupportedDestination[] = [
    { slug: "kolkata", name: "Kolkata", country: "India" },
    { slug: "jaipur", name: "Jaipur", country: "India" },
    { slug: "singapore", name: "Singapore", country: "Singapore" },
  ];

  it("says why it can't be planned and names where can", async () => {
    const trip = {
      ...tierOf(jaipurTrip({ status: "draft", current_version_id: null, approved_version_id: null }), "insufficient"),
      destination: { ...jaipurTrip().destination, name: "Nowhere Point", tier: "insufficient" as const },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        const path = url.replace("/api/v1", "");
        const body = path === `/trips/${trip.id}` ? trip : path === "/destinations/supported" ? SUPPORTED : null;
        return new Response(JSON.stringify(body ?? { error: { code: "not_found", message: "Not found." } }), {
          status: body ? 200 : 404,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const router = createMemoryRouter([{ path: "/trips/:tripId", element: <TripPage /> }], {
      initialEntries: [`/trips/${trip.id}`],
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider>
          <RouterProvider router={router} />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Fully supported destinations: Kolkata, Jaipur, Singapore.")).toBeInTheDocument();
    expect(screen.getByText(/Too little map data to plan here/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No plan yet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Plan this trip/ })).not.toBeInTheDocument();
  });
});
