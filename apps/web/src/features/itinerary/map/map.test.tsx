import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import type { DayRoute, SourceRef } from "@/lib/api/generated";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

import { ItineraryWorkspace } from "../ItineraryWorkspace";
import { boundsOf, mapDay, mapDays } from "./map-data";
import MapPanel from "./MapPanel";

const OSRM: SourceRef = {
  type: "api_live",
  name: "OSRM",
  status: "verified",
  reason: null,
  reviewed_at: null,
  retrieved_at: "2027-01-20T10:00:00Z",
  licence: "ODbL",
  attribution: "© OpenStreetMap contributors",
  confidence: "high",
  url: null,
};

/** The map is its own chunk: its first import in a busy test worker can pass 1 s. */
const LAZY = { timeout: 5_000 };

/** The golden version, with day 1 given OSRM's road geometry. */
function withRoad() {
  const version = goldenVersion("jaipur_proposed");
  const road: DayRoute = {
    approximate: false,
    coordinates: [
      [75.8513, 26.9855],
      [75.84, 26.95],
      [75.8236, 26.9189],
    ],
    source: OSRM,
  };
  version.days[0] = { ...version.days[0]!, route: road };
  return version;
}

function renderMap(version = goldenVersion("jaipur_proposed"), onSelectStop = vi.fn()) {
  render(
    <TooltipProvider>
      <MapPanel version={version} onSelectStop={onSelectStop} />
    </TooltipProvider>,
  );
  return onSelectStop;
}

const markers = () => screen.getAllByRole("button", { name: /^Day \d, stop \d:/ });
const routes = (container: HTMLElement = document.body) => [...container.querySelectorAll("path.travel-route")];

describe("map data (MAP-01, MAP-06)", () => {
  it("numbers stops in the order the day shows them, and turns GeoJSON round", () => {
    const version = withRoad();
    const day2 = mapDay(version.days[1]!);
    // Day 2 lists City Palace (evening) first in the version, but the morning comes first.
    expect(day2.stops.map((s) => [s.number, s.name])).toEqual([
      [1, "Hawa Mahal"],
      [2, "City Palace"],
    ]);
    expect(mapDay(version.days[0]!).line).toMatchObject({
      approximate: false,
      positions: [
        [26.9855, 75.8513],
        [26.95, 75.84],
        [26.9189, 75.8236],
      ],
    });
  });

  it("falls back to a straight, approximate line through the stops when there is no geometry", () => {
    const day1 = mapDay(goldenVersion("jaipur_proposed").days[0]!);
    expect(day1.line).toEqual({
      approximate: true,
      source: null,
      positions: [
        [26.9855, 75.8513],
        [26.9189, 75.8236],
      ],
    });
  });

  it("names where each leg starts, from the version's own order", () => {
    const day2 = mapDay(goldenVersion("jaipur_proposed").days[1]!);
    expect(day2.legs.map(({ from, to }) => `${from} → ${to}`)).toEqual(["City Palace → Hawa Mahal"]);
  });

  it("draws nothing for a day without stops, and bounds what there is", () => {
    const empty = { ...goldenVersion("jaipur_proposed").days[0]!, slots: [], route: null };
    expect(mapDay(empty)).toMatchObject({ stops: [], line: null, legs: [] });
    expect(boundsOf([mapDay(empty)])).toBeNull();
    expect(boundsOf(mapDays(goldenVersion("jaipur_proposed")))).toEqual([
      [26.9158, 75.8],
      [26.9855, 75.8513],
    ]);
  });
});

describe("MapPanel (T-128)", () => {
  it("shows a numbered marker per stop, in its day's colour (MAP-01)", () => {
    renderMap();
    expect(markers().map((m) => m.getAttribute("title"))).toEqual([
      "Day 1, stop 1: Amber Fort",
      "Day 1, stop 2: Johari Bazaar",
      "Day 2, stop 1: Hawa Mahal",
      "Day 2, stop 2: City Palace",
      "Day 3, stop 1: Jantar Mantar",
      "Day 3, stop 2: Rawat Mishthan Bhandar",
    ]);
    const first = screen.getByRole("button", { name: "Day 1, stop 1: Amber Fort" });
    expect(first).toHaveTextContent("1");
    expect(first.querySelector("span")).toHaveClass("border-day-1");
    expect(screen.getByRole("button", { name: "Day 3, stop 2: Rawat Mishthan Bhandar" }).querySelector("span")).toHaveClass(
      "border-day-3",
    );
  });

  it("keeps OpenStreetMap's attribution on the map (MAP-05)", () => {
    renderMap();
    const attribution = document.querySelector<HTMLElement>(".leaflet-control-attribution")!;
    expect(attribution).toBeVisible();
    expect(attribution).toHaveTextContent("© OpenStreetMap contributors");
    expect(within(attribution).getByRole("link", { name: "OpenStreetMap" })).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/copyright",
    );
  });

  it("draws dashed lines labelled approximate where there is no route geometry (MAP-06)", () => {
    renderMap();
    const lines = routes();
    expect(lines).toHaveLength(3);
    for (const line of lines) expect(line).toHaveAttribute("stroke-dasharray", "6 8");
    expect(lines[1]).toHaveClass("stroke-day-2");
    expect(screen.getByText("Day 1 · approximate")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Map legend" })).toHaveTextContent("approximate (straight line)");
  });

  it("draws OSRM's road solid, and says nothing about approximation when none is shown", () => {
    renderMap(withRoad());
    fireEvent.click(screen.getByRole("button", { name: "Day 1" }));
    const [road] = routes();
    expect(routes()).toHaveLength(1);
    expect(road).not.toHaveAttribute("stroke-dasharray");
    expect(screen.queryByText(/approximate/)).not.toBeInTheDocument();
  });

  it("filters to one day, and back (MAP-02)", () => {
    renderMap();
    expect(screen.getByRole("button", { name: "All days" })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: "Day 2" }));
    expect(screen.getByRole("button", { name: "Day 2" })).toHaveAttribute("aria-pressed", "true");
    expect(markers().map((m) => m.getAttribute("title"))).toEqual([
      "Day 2, stop 1: Hawa Mahal",
      "Day 2, stop 2: City Palace",
    ]);
    expect(routes()).toHaveLength(1);
    expect(routes()[0]).toHaveClass("stroke-day-2");

    fireEvent.click(screen.getByRole("button", { name: "All days" }));
    expect(markers()).toHaveLength(6);
  });

  it("lists each leg's time and distance with their sources (MAP-02)", () => {
    renderMap();
    fireEvent.click(screen.getByRole("button", { name: "Day 2" }));
    const legs = screen.getByRole("region", { name: "Legs" });
    const [leg] = within(legs).getAllByRole("listitem");
    expect(leg).toHaveTextContent("City Palace → Hawa Mahal:");
    expect(leg).toHaveTextContent("14 min");
    expect(leg).toHaveTextContent("drive");
    expect(leg).toHaveTextContent("4.2 km");
    expect(within(leg!).getAllByRole("button", { name: /^Source: / })).toHaveLength(2);
  });

  it("asks for the stop's card on a click, Enter or Space", () => {
    const onSelectStop = renderMap();
    fireEvent.click(screen.getByRole("button", { name: "Day 2, stop 2: City Palace" }));
    expect(onSelectStop).toHaveBeenLastCalledWith("act_03");

    const bazaar = screen.getByRole("button", { name: "Day 1, stop 2: Johari Bazaar" });
    fireEvent.keyDown(bazaar, { key: "Enter" });
    expect(onSelectStop).toHaveBeenLastCalledWith("act_02");
    fireEvent.keyDown(bazaar, { key: " " });
    fireEvent.keyDown(bazaar, { key: "Tab" });
    expect(onSelectStop).toHaveBeenCalledTimes(3);
  });
});

describe("the map in the workspace", () => {
  afterEach(() => vi.restoreAllMocks());

  it("scrolls to a stop's card when its marker is clicked (T-128 check)", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    render(
      <TooltipProvider>
        <ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />
      </TooltipProvider>,
    );

    // Narrower than desktop (jsdom matches no media query): the map is a view of its own.
    expect(screen.queryByRole("region", { name: "Map" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    fireEvent.click(await screen.findByRole("button", { name: "Day 3, stop 1: Jantar Mantar" }, LAZY));

    // Back on the itinerary, at the card, with focus on it.
    expect(screen.getByRole("button", { name: "Itinerary" })).toHaveAttribute("aria-pressed", "true");
    const card = screen.getByRole("article", { name: "Jantar Mantar" });
    await waitFor(() => expect(scroll.mock.contexts).toContain(card));
    expect(card).toHaveFocus();
    expect(card).toBeVisible();
  });

  it("shows the days and the map side by side on desktop", async () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query) =>
        ({
          matches: query === "(min-width: 1280px)",
          media: query,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    );
    render(
      <TooltipProvider>
        <ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />
      </TooltipProvider>,
    );
    expect(await screen.findByRole("region", { name: "Map" }, LAZY)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Days" })).toBeVisible();
    // The days are always there, so the switch offers what goes beside them.
    expect(screen.queryByRole("button", { name: "Itinerary" })).not.toBeInTheDocument();
  });
});
