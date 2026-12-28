import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { addDays, format } from "date-fns";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_PREFERENCES } from "@/features/preferences/preferences";
import type { CheapestPlan, DestinationSuggestion, PreferencesRead } from "@/lib/api/generated";
import { setAccessToken } from "@/lib/api/client";
import { ASHA, fakeApi, ok, renderApp, session } from "@/test/app";

// Hand-made, shaped like the API's replies; not real data.
const JAIPUR = {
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
  coverage: { tier: "unchecked" },
} as DestinationSuggestion;

const SAVED: PreferencesRead = {
  ...NO_PREFERENCES,
  styles: ["foodie", "cultural"],
  interests: ["food", "art"],
  budget_band: "moderate",
  stay_tier: "budget",
  transport: "walking",
  pace: "packed",
  saved_at: "2026-12-24T09:00:00Z",
};

const MISSING = {
  value: null,
  source: { type: "unavailable", name: "No source", status: "unavailable", reason: "no_stay_or_meal_price" },
} as const;
const band = (value: number) =>
  ({ value, source: { type: "derived", name: "Budget band × cheapest plan", status: "estimated" } }) as const;

/** As the API answers: the cheapest plan, and each band's amount, which the API works out. */
function cheapest(value: number | null): CheapestPlan {
  return {
    slug: "jaipur",
    days: 3,
    travellers: 2,
    stay_tier: "budget",
    currency: "INR",
    amount_minor:
      value === null
        ? MISSING
        : { value, source: { type: "derived", name: "Cheapest plan at this stay tier", status: "estimated" } },
    // Deliberately not 1.3 × 10,000: the page shows the API's amount and adds nothing up.
    by_band:
      value === null
        ? { tight: MISSING, moderate: MISSING, generous: MISSING }
        : { tight: band(1_050_000), moderate: band(1_300_100), generous: band(2_000_000) },
  };
}

const signedIn = { "POST /auth/refresh": session(ASHA), "GET /destinations/supported": ok([]) };
const START = format(addDays(new Date(), 30), "yyyy-MM-dd");
const group = (name: string) => within(screen.getByRole("radiogroup", { name }));

async function pickJaipur() {
  const input = screen.getByLabelText("Destination");
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: "jaipur" } });
  fireEvent.click(await screen.findByText("Rajasthan, India"));
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("S5 starts from the saved preferences (T-106, PREF-03)", () => {
  it("pre-fills style, interests, pace, stay and transport, and says so", async () => {
    fakeApi({ ...signedIn, "GET /users/me/preferences": ok(SAVED) });
    renderApp("/trips/new");
    await screen.findByText(/Started from your saved preferences/);

    expect(group("Travel style").getByRole("radio", { name: /Foodie/ })).toBeChecked(); // the first saved one
    expect(screen.getByRole("button", { name: "Food" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Art" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "History" })).toHaveAttribute("aria-pressed", "false");
    expect(group("Pace").getByRole("radio", { name: /Packed/ })).toBeChecked();
    expect(group("Where you'll stay").getByRole("radio", { name: /Budget/ })).toBeChecked();
    expect(group("Getting around").getByRole("radio", { name: /Walking/ })).toBeChecked();
  });

  it("keeps the form's defaults when nothing is saved", async () => {
    fakeApi({ ...signedIn, "GET /users/me/preferences": ok({ ...NO_PREFERENCES, saved_at: null }) });
    renderApp("/trips/new");
    await screen.findByRole("heading", { level: 1, name: "Plan a trip" });
    expect(screen.queryByText(/Started from your saved preferences/)).not.toBeInTheDocument();
    expect(group("Pace").getByRole("radio", { name: /Balanced/ })).toBeChecked();
    expect(group("Where you'll stay").getByRole("radio", { name: /Mid-range/ })).toBeChecked();
  });

  it("suggests the saved budget band as an amount, filled in only when asked", async () => {
    const calls = fakeApi({
      ...signedIn,
      "GET /users/me/preferences": ok(SAVED),
      "GET /destinations/search": ok({ items: [JAIPUR] }),
      "GET /destinations/coverage": ok({ tier: "curated", curated_slug: "jaipur", counts: null }),
      "GET /destinations/cheapest-plan": ok(cheapest(1_000_000)),
    });
    renderApp(`/trips/new?start=${START}&days=3&travellers=2`);
    await screen.findByText(/Started from your saved preferences/);
    await pickJaipur();

    const use = await screen.findByRole("button", { name: "Use ₹13,001" });
    expect(screen.getByText(/1\.3 × the cheapest plan here/)).toHaveTextContent("₹10,000 for stays and food");
    expect(calls).toContain(`GET /destinations/cheapest-plan?slug=jaipur&days=3&travellers=2&stay_tier=budget`);
    expect(screen.getByLabelText("Budget for the whole trip")).toHaveValue(""); // a suggestion, not filled in

    fireEvent.click(use);
    await waitFor(() => expect(screen.getByLabelText("Budget for the whole trip")).toHaveValue("13001"));
  });

  it("says when the place has no prices to suggest from, rather than guessing", async () => {
    fakeApi({
      ...signedIn,
      "GET /users/me/preferences": ok(SAVED),
      "GET /destinations/search": ok({ items: [JAIPUR] }),
      "GET /destinations/coverage": ok({ tier: "curated", curated_slug: "jaipur", counts: null }),
      "GET /destinations/cheapest-plan": ok(cheapest(null)),
    });
    renderApp(`/trips/new?start=${START}&days=3&travellers=2`);
    await screen.findByText(/Started from your saved preferences/);
    await pickJaipur();

    expect(await screen.findByText(/has no budget prices to suggest an amount from/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Use / })).not.toBeInTheDocument();
  });

  it("suggests nothing for a place without curated prices", async () => {
    const calls = fakeApi({
      ...signedIn,
      "GET /users/me/preferences": ok(SAVED),
      "GET /destinations/search": ok({ items: [JAIPUR] }),
      "GET /destinations/coverage": ok({ tier: "map_only", curated_slug: null, counts: null }),
    });
    renderApp(`/trips/new?start=${START}&days=3&travellers=2`);
    await screen.findByText(/Started from your saved preferences/);
    await pickJaipur();
    await waitFor(() => expect(calls.some((c) => c.startsWith("GET /destinations/coverage"))).toBe(true));
    expect(calls.some((c) => c.includes("cheapest-plan"))).toBe(false);
    expect(screen.queryByText(/Your saved budget is/)).not.toBeInTheDocument();
  });
});
