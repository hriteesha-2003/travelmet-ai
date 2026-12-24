import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DestinationSuggestion } from "@/lib/api/generated";

import { DestinationCombobox } from "./DestinationCombobox";
import { placeLabel } from "./place-label";

// Hand-made results shaped like the API's, not real Photon output.
const source = { type: "api_live", name: "Photon", status: "verified" } as const;
function suggestion(over: Partial<DestinationSuggestion>): DestinationSuggestion {
  return {
    name: "Jaipur",
    region: "Rajasthan",
    country: "India",
    country_code: "IN",
    lat: 26.9155,
    lon: 75.819,
    kind: "city",
    osm_id: "R1",
    time_zone: { value: "Asia/Kolkata", source: { ...source, type: "derived", name: "timezonefinder" } },
    source: { ...source, url: "https://www.openstreetmap.org/relation/1", attribution: "© OpenStreetMap contributors" },
    coverage: { tier: "curated", curated_slug: "jaipur" },
    ...over,
  };
}
const JAIPUR = suggestion({});
const JAIPA = suggestion({ name: "Jaipa", region: "Madhya Pradesh", osm_id: "R2", coverage: { tier: "unchecked" } });

type Reply = { status: number; body: unknown };
const ok = (items: DestinationSuggestion[]): Reply => ({ status: 200, body: { items } });
const UNAVAILABLE: Reply = {
  status: 503,
  body: {
    error: {
      code: "geocoding_unavailable",
      message: "Search is temporarily unavailable. Please try again in a moment.",
      details: {},
      request_id: "r1",
    },
  },
};

function fakeApi(...replies: Reply[]) {
  const urls: string[] = [];
  const fetchMock = vi.fn(async (url: string) => {
    urls.push(url);
    const reply = replies.length > 1 ? replies.shift()! : replies[0]!;
    return new Response(JSON.stringify(reply.body), {
      status: reply.status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return urls;
}

const picked = vi.fn();

function Harness() {
  const [value, setValue] = useState<DestinationSuggestion | null>(null);
  return (
    <DestinationCombobox
      value={value}
      onChange={(place) => {
        picked(place);
        setValue(place);
      }}
    />
  );
}

function renderBox() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Harness />
    </QueryClientProvider>,
  );
  return screen.getByLabelText("Destination") as HTMLInputElement;
}

function type(input: HTMLInputElement, text: string) {
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: text } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  picked.mockReset();
});

describe("DestinationCombobox (T-108)", () => {
  it("waits for a pause in typing, then searches once", async () => {
    const urls = fakeApi(ok([JAIPUR, JAIPA]));
    const input = renderBox();

    type(input, "j");
    type(input, "ja");
    type(input, "jai");
    type(input, "jaip");

    expect(await screen.findByText("Jaipa")).toBeInTheDocument();
    expect(urls).toEqual(["/api/v1/destinations/search?q=jaip"]);
    // Region and country tell namesakes apart; each result shows its tier as text.
    expect(screen.getByText("Rajasthan, India")).toBeInTheDocument();
    expect(screen.getByText("Curated")).toBeInTheDocument();
    expect(screen.getByText("Not curated")).toBeInTheDocument();
    expect(screen.getByText(/© OpenStreetMap contributors/)).toBeInTheDocument();
  });

  it("does not search for a single character", async () => {
    const urls = fakeApi(ok([JAIPUR]));
    const input = renderBox();

    type(input, " j ");
    await new Promise((r) => setTimeout(r, 450));

    expect(urls).toEqual([]);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("selection fills name, coordinates, time zone and tier", async () => {
    fakeApi(ok([JAIPUR, JAIPA]));
    const input = renderBox();
    type(input, "jaipur");

    fireEvent.click(await screen.findByText("Rajasthan, India"));

    expect(picked).toHaveBeenLastCalledWith(JAIPUR);
    const chosen = picked.mock.lastCall![0] as DestinationSuggestion;
    expect([chosen.name, chosen.lat, chosen.lon]).toEqual(["Jaipur", 26.9155, 75.819]);
    expect(chosen.time_zone.value).toBe("Asia/Kolkata");
    expect(chosen.coverage.tier).toBe("curated");
    expect(input.value).toBe("Jaipur, Rajasthan, India");
    // TRIP-08: the tier and what it means, before submit.
    expect(screen.getByText(/cost estimates\./)).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("says whether its list is open, and points to it only while it is (T-406)", async () => {
    fakeApi(ok([JAIPUR]));
    const input = renderBox();
    expect(input).toHaveAttribute("aria-expanded", "false");
    expect(input).not.toHaveAttribute("aria-controls");

    type(input, "jaipur");
    await screen.findByText("Rajasthan, India");
    expect(input).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(input.getAttribute("aria-controls")!)).toHaveAttribute("role", "listbox");

    fireEvent.keyDown(input, { key: "Escape" });
    expect(input).toHaveAttribute("aria-expanded", "false");
    expect(input).not.toHaveAttribute("aria-controls");
  });

  it("can be used from the keyboard", async () => {
    fakeApi(ok([JAIPUR, JAIPA]));
    const input = renderBox();
    type(input, "jaip");
    await screen.findByText("Jaipa");

    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(picked).toHaveBeenLastCalledWith(JAIPA);
    expect(screen.getByText(/Map coverage couldn't be checked yet/)).toBeInTheDocument();
  });

  it("typing again clears the choice", async () => {
    fakeApi(ok([JAIPUR]));
    const input = renderBox();
    type(input, "jaipur");
    fireEvent.click(await screen.findByText("Rajasthan, India"));

    type(input, "Jaipur, Raj");

    expect(picked).toHaveBeenLastCalledWith(null);
  });

  it("says so when nothing matches", async () => {
    fakeApi(ok([]));
    const input = renderBox();

    type(input, "zzqx");

    expect(await screen.findByText("No places match “zzqx”.")).toBeInTheDocument();
  });

  it("shows the outage message and retries on request", async () => {
    const urls = fakeApi(UNAVAILABLE, ok([JAIPUR]));
    const input = renderBox();
    type(input, "jaipur");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Search is temporarily unavailable.");

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Rajasthan, India")).toBeInTheDocument();
    expect(urls).toHaveLength(2);
  });

  it("says when to search again after too many searches (T-404, §16.3)", async () => {
    const limited: Reply = {
      status: 429,
      body: {
        error: {
          code: "rate_limited",
          message: "Too many searches. You can search again in 40 seconds.",
          details: { retry_after_s: 40 },
          request_id: "r2",
        },
      },
    };
    const urls = fakeApi(limited);
    const input = renderBox();
    type(input, "jaipur");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many searches. You can search again in 40 seconds.",
    );
    expect(urls).toHaveLength(1); // no retry of its own: that would only use up more of the limit
  });
});

describe("placeLabel", () => {
  it("skips missing parts", () => {
    expect(placeLabel(suggestion({ region: null }))).toBe("Jaipur, India");
  });
});
