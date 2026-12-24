// T-214 (TRIP-09): a place we have no prices for takes the traveller's own estimates on
// the trip form, and its budget shows them as "Your estimate".
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import { BudgetView } from "@/features/budget/BudgetView";
import { setAccessToken } from "@/lib/api/client";
import type { ItineraryBudget, SourceRef, Trip } from "@/lib/api/generated";
import { ASHA, fakeApi, ok, renderApp, session } from "@/test/app";
import { jaipurTrip } from "@/test/fixtures";

const curated = jaipurTrip();
const mapOnly = jaipurTrip({
  destination: { ...curated.destination, slug: null, tier: "map_only" },
  cost_assumptions: { stay_per_night_minor: 300_000, food_per_person_day_minor: 80_000 },
});

function edit(trip: Trip) {
  fakeApi({
    "POST /auth/refresh": session(ASHA),
    "GET /trips/t1": ok(trip),
    "GET /destinations/supported": ok([]),
    "PATCH /trips/t1": ok(trip),
  });
  renderApp("/trips/t1/edit");
}

const sent = () => {
  const call = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === "PATCH");
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>;
};
const fields = () => screen.queryByRole("group", { name: "Your own cost estimates (optional)" });

afterEach(() => {
  cleanup();
  setAccessToken(null);
});

describe("Your own cost estimates on the trip form (TRIP-09)", () => {
  it("are offered for a Map-only place, start from the trip, and are sent in minor units", async () => {
    edit(mapOnly);
    await screen.findByRole("heading", { name: "Edit your trip" });
    const group = within(fields()!);
    expect(group.getByLabelText("Stay per night")).toHaveValue("3000");
    expect(group.getByLabelText("Food per person per day")).toHaveValue("800");
    expect(group.getByLabelText("Local transport per day")).toHaveValue("");

    fireEvent.change(group.getByLabelText("Local transport per day"), { target: { value: "450.50" } });
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]!);

    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(true));
    expect(sent().cost_assumptions).toEqual({
      stay_per_night_minor: 300_000,
      food_per_person_day_minor: 80_000,
      transport_per_day_minor: 45_050,
    });
  });

  it("clearing them all sends null", async () => {
    edit(mapOnly);
    await screen.findByRole("heading", { name: "Edit your trip" });
    const group = within(fields()!);
    fireEvent.change(group.getByLabelText("Stay per night"), { target: { value: "" } });
    fireEvent.change(group.getByLabelText("Food per person per day"), { target: { value: "" } });
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]!);

    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(true));
    expect(sent().cost_assumptions).toBeNull();
  });

  it("says when one isn't a number, and sends nothing", async () => {
    edit(mapOnly);
    await screen.findByRole("heading", { name: "Edit your trip" });
    fireEvent.change(within(fields()!).getByLabelText("Stay per night"), { target: { value: "lots" } });
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]!);

    expect(await within(fields()!).findByText("Enter a number, like 25000.")).toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.some(([, i]) => i?.method === "PATCH")).toBe(false);
  });

  it("aren't offered where we have prices", async () => {
    edit(curated);
    await screen.findByRole("heading", { name: "Edit your trip" });
    expect(fields()).toBeNull();
  });
});

const theirs = (what: string): SourceRef => ({ type: "user_input", name: `Your estimate: ${what}`, status: "estimated" });
const inr = (minor: number) => ({ low_minor: minor, typical_minor: minor, high_minor: minor, currency: "INR" as const });

describe("A budget from their figures (the T-214 check)", () => {
  it("shows user_input lines as Your estimate, with what each was multiplied by", () => {
    const budget: ItineraryBudget = {
      ...inr(1_386_000),
      per_person_minor: 693_000,
      remaining_minor: 2_614_000,
      utilisation: 0.3465,
      unknown_items: 4,
      source: { type: "derived", name: "Calculated", status: "estimated" },
      lines: [
        { category: "stay", amount: { value: inr(900_000), source: theirs("Stay per night × days") }, unknown_items: 0 },
        {
          category: "food",
          amount: { value: inr(360_000), source: theirs("Food per person per day × travellers × days") },
          unknown_items: 0,
        },
        {
          category: "transport",
          amount: { value: null, source: { type: "unavailable", name: "Calculated", status: "unavailable", reason: "no_price" } },
          unknown_items: 1,
        },
        {
          category: "activities",
          amount: { value: null, source: { type: "unavailable", name: "Calculated", status: "unavailable", reason: "no_price" } },
          unknown_items: 3,
        },
        {
          category: "buffer",
          amount: { value: inr(126_000), source: { type: "derived", name: "Calculated: 10% of the known subtotal", status: "estimated" } },
          unknown_items: 0,
        },
      ],
    };
    render(
      <TooltipProvider>
        <BudgetView version={{ budget, fx: null }} trip={mapOnly} />
      </TooltipProvider>,
    );

    const stay = within(document.querySelector('[data-line="stay"]') as HTMLElement);
    expect(stay.getByText("Your estimate")).toBeInTheDocument();
    expect(stay.getByText("Stay per night × days")).toBeInTheDocument();
    const food = within(document.querySelector('[data-line="food"]') as HTMLElement);
    expect(food.getByText("Food per person per day × travellers × days")).toBeInTheDocument();
    // The legend explains the label only when a line uses it.
    expect(screen.getByText(/A figure you gave for a place we have no prices for/)).toBeInTheDocument();
  });
});
