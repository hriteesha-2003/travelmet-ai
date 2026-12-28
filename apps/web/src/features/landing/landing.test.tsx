// S1 Landing (DISC-01, DISC-02, T-132, T-411). T-132's check: "Search hands off to
// S5". What the search holds arrives in Create Trip, for a signed-in user and through
// the sign-in detour alike. The URL format itself is in features/trips/handoff.test.ts.
// T-411 adds the full-bleed photo, the feature strip and the destination cards, whose
// photos are credited under an allowlisted licence (DATA-11).
import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { allowedLicence } from "@/features/itinerary/photos";
import { setAccessToken } from "@/lib/api/client";
import { ASHA, SIGNED_OUT, fakeApi, ok, renderApp, session } from "@/test/app";

import { HERO, LAUNCH_DESTINATIONS } from "./destinations";

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

const NO_PLACES = ok({ items: [] });

function search({ where, travellers, budget }: { where?: string; travellers?: number; budget?: string }) {
  const form = screen.getByRole("search", { name: "Plan a trip" });
  if (where !== undefined) fireEvent.change(within(form).getByLabelText("Where to?"), { target: { value: where } });
  if (travellers !== undefined) {
    fireEvent.change(within(form).getByLabelText("Travellers"), { target: { value: String(travellers) } });
  }
  if (budget !== undefined) fireEvent.change(within(form).getByLabelText("Budget"), { target: { value: budget } });
  fireEvent.click(within(form).getByRole("button", { name: "Plan my trip" }));
}

describe("the landing page", () => {
  it("has the headline, the search, how it works, the demo and the footer", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Your next journey, intelligently planned." }),
    ).toBeInTheDocument();
    const form = screen.getByRole("search", { name: "Plan a trip" });
    for (const label of ["Where to?", "When", "Travellers", "Budget"]) {
      expect(within(form).getByLabelText(label)).toBeInTheDocument();
    }
    const steps = within(screen.getByRole("region", { name: "How it works" })).getAllByRole("listitem");
    expect(steps).toHaveLength(3);
    expect(steps[0]).toHaveTextContent("Step 1: Tell us about the trip");
    expect(await screen.findByRole("button", { name: "Try the demo" })).toBeInTheDocument();

    const footer = screen.getByRole("navigation", { name: "Site" });
    for (const [name, href] of [
      ["About", "/about"],
      ["Privacy", "/privacy"],
      ["Terms", "/terms"],
    ]) {
      expect(within(footer).getByRole("link", { name })).toHaveAttribute("href", href);
    }
  });

  it("shows the launch destinations, each opening Create Trip with its name (DISC-02)", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");

    const grid = await screen.findByRole("region", { name: "Planned in full, costs included" });
    const cards = within(grid).getAllByRole("article");
    expect(cards.map((card) => within(card).getByRole("heading").textContent)).toEqual([
      "Kolkata",
      "Jaipur",
      "Singapore",
    ]);
    for (const card of cards) {
      const name = within(card).getByRole("heading").textContent ?? "";
      expect(within(card).getByRole("link", { name: `Plan a trip to ${name}` })).toHaveAttribute(
        "href",
        `/trips/new?destination=${name}&travellers=2`,
      );
      expect(within(card).getByText("Curated")).toBeInTheDocument();
      expect(within(card).getByRole("img").getAttribute("alt")).toMatch(new RegExp(name));
    }
  });

  it("shows each city live from the API: its photo, summary and today's forecast (ADR 0073)", async () => {
    const commons = { type: "wikimedia_commons", name: "Wikimedia Commons", status: "verified" };
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "GET /destinations/featured": ok([
        {
          slug: "kolkata",
          name: "Kolkata",
          country: "India",
          description: {
            text: "Kolkata is the capital of the Indian state of West Bengal.",
            source: { type: "wikipedia", name: "Wikipedia", status: "verified", url: "https://en.wikipedia.org/wiki/Kolkata" },
          },
          photo: {
            url: "https://upload.wikimedia.org/thumb/kolkata.jpg",
            file_page: "https://commons.wikimedia.org/wiki/File:Kolkata.jpg",
            author: "A. Photographer",
            licence: "CC BY-SA 4.0",
            source: commons,
          },
          weather: {
            date: "2027-01-03",
            t_max_c: 27.6,
            t_min_c: 15.2,
            rain_prob: 10,
            summary: "Mainly clear",
            source: { type: "api_live", name: "Open-Meteo", status: "forecast" },
          },
        },
        { slug: "singapore", name: "Singapore", country: "Singapore", description: null, photo: null, weather: null },
      ]),
    });
    renderApp("/");

    const grid = await screen.findByRole("region", { name: "Planned in full, costs included" });
    const kolkata = await within(grid).findByRole("article", { name: "Kolkata" });
    const weather = within(kolkata).getByText("Forecast · Open-Meteo").closest("p");
    expect(weather).toHaveTextContent("Today 28° / 15° · Mainly clear");
    expect(weather).toHaveTextContent("10% chance of rain");
    expect(within(kolkata).getByText(/capital of the Indian state/)).toBeInTheDocument();
    expect(within(kolkata).getByRole("link", { name: /From Wikipedia/ })).toHaveAttribute(
      "href",
      "https://en.wikipedia.org/wiki/Kolkata",
    );
    expect(within(kolkata).getByRole("img")).toHaveAttribute("src", "https://upload.wikimedia.org/thumb/kolkata.jpg");
    expect(
      within(kolkata).getByRole("link", { name: "A. Photographer, on Wikimedia Commons (opens in a new tab)" }),
    ).toHaveAttribute("href", "https://commons.wikimedia.org/wiki/File:Kolkata.jpg");
    expect(within(kolkata).getByRole("link", { name: "Plan a trip to Kolkata" })).toHaveAttribute(
      "href",
      "/trips/new?destination=Kolkata&travellers=2",
    );

    // What the API couldn't fetch: the bundled photo and line, and no weather at all.
    const singapore = within(grid).getByRole("article", { name: "Singapore" });
    expect(within(singapore).queryByText(/Today/)).not.toBeInTheDocument();
    const bundled = LAUNCH_DESTINATIONS.find((d) => d.slug === "singapore")!;
    expect(within(singapore).getByText(bundled.line)).toBeInTheDocument();
    expect(within(singapore).getByRole("img").getAttribute("alt")).toBe(bundled.photo.alt);
  });

  it("shows every photo with its author and licence beside it (DATA-11)", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");
    await screen.findByRole("region", { name: "Planned in full, costs included" });

    const photos = [HERO, ...LAUNCH_DESTINATIONS.map((d) => d.photo)];
    expect(screen.getAllByRole("img")).toHaveLength(photos.length);
    for (const { credit } of photos) {
      const authors = screen.getAllByRole("link", { name: `${credit.author}, on Wikimedia Commons (opens in a new tab)` });
      expect(authors.map((a) => a.getAttribute("href"))).toContain(credit.page);
      const licence = screen.getAllByRole("link", { name: `${credit.licence} licence (opens in a new tab)` })[0]!;
      expect(licence).toHaveAttribute("href", credit.licenceUrl);
      expect(licence).toHaveAttribute("rel", "noopener noreferrer");
    }
    expect(screen.getAllByText(/^Photo \(cropped\):/)).toHaveLength(photos.length);
  });

  it("uses only Commons photos under a licence on the allowlist (DATA-11)", () => {
    for (const photo of [HERO, ...LAUNCH_DESTINATIONS.map((d) => d.photo)]) {
      expect(allowedLicence(photo.credit.licence), photo.credit.page).toBe(true);
      expect(photo.credit.page).toMatch(/^https:\/\/commons\.wikimedia\.org\/wiki\/File:/);
      expect(photo.credit.licenceUrl).toMatch(/^https:\/\/creativecommons\.org\/licenses\//);
      expect(photo.credit.author.trim()).not.toBe("");
      expect(photo.alt.length).toBeGreaterThan(20);
    }
  });

  it("offers a signed-in user their trips, not the demo", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA) });
    renderApp("/");

    expect(await screen.findByRole("link", { name: "Your trips" })).toHaveAttribute("href", "/dashboard");
    expect(screen.queryByRole("button", { name: "Try the demo" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
  });
});

describe("the search hands off to Create Trip (S5)", () => {
  it("fills in S5 with what was entered", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), "GET /destinations/search": NO_PLACES });
    const router = renderApp("/");
    await screen.findByRole("link", { name: "Your trips" });

    search({ where: "Jaipur", travellers: 3, budget: "40000" });

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/trips/new");
    expect(screen.getByLabelText("Destination")).toHaveValue("Jaipur");
    expect(screen.getByLabelText("Travellers")).toHaveValue(3);
    expect(screen.getByLabelText("Budget for the whole trip")).toHaveValue("40000");
    expect(screen.getByRole("combobox", { name: "Currency" })).toHaveTextContent("INR");
  });

  it("keeps the search through signing in", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/login": session(ASHA),
      "GET /destinations/search": NO_PLACES,
    });
    const router = renderApp("/");
    await screen.findByRole("button", { name: "Try the demo" });

    search({ where: "Kolkata", travellers: 4 });

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    const next = new URLSearchParams(router.state.location.search).get("next") ?? "";
    expect(next).toBe("/trips/new?destination=Kolkata&travellers=4");
    // A new visitor's way, sign-up, keeps it too.
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      `/register?next=${encodeURIComponent(next)}`,
    );

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long enough passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(screen.getByLabelText("Destination")).toHaveValue("Kolkata");
    expect(screen.getByLabelText("Travellers")).toHaveValue(4);
  });

  it("fills in S5's dates from the search", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), "GET /destinations/search": NO_PLACES });
    renderApp("/trips/new?start=2027-03-10&days=3&travellers=2");

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(screen.getByText("10 Mar – 12 Mar 2027")).toBeInTheDocument();
  });

  it("stops on a budget S5 couldn't read, and stays on the page", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA) });
    const router = renderApp("/");
    await screen.findByRole("link", { name: "Your trips" });

    search({ budget: "lots" });

    expect(await screen.findByText("Enter a number, like 25000.")).toBeInTheDocument();
    expect(screen.getByLabelText("Budget")).toHaveAttribute("aria-invalid", "true");
    expect(router.state.location.pathname).toBe("/");
  });
});

describe("the footer pages", () => {
  it.each([
    ["/about", "About Travelmet AI", /© OpenStreetMap contributors/],
    ["/privacy", "Privacy", /You can delete your account, with all its trips and plans, from your profile/],
    ["/terms", "Terms", /Travelmet doesn't book anything/],
  ])("%s says what it covers", async (path, title, text) => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp(path);

    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Site" })).toBeInTheDocument();
  });

  it("shows the system status on About", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/about");
    expect(await screen.findByRole("heading", { name: "System status" })).toBeInTheDocument();
  });
});
