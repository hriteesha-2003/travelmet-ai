import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import { ItineraryWorkspace } from "@/features/itinerary/ItineraryWorkspace";
import type { ItineraryBudget, VersionRead } from "@/lib/api/generated";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

import { BudgetView } from "./BudgetView";

/** The map is its own chunk: its first import in a busy test worker can pass 1 s. */
const LAZY = { timeout: 5_000 };

function renderBudget(version: Pick<VersionRead, "budget" | "fx">, trip = jaipurTrip()) {
  return render(
    <TooltipProvider>
      <BudgetView version={version} trip={trip} />
    </TooltipProvider>,
  );
}

/** The minor units an element shows, as the page wrote them. */
const minor = (el: Element | null) => Number(el?.querySelector("[data-minor]")?.getAttribute("data-minor"));
const definition = (term: string) => screen.getByText(term, { selector: "dt" }).nextElementSibling;
const line = (category: string) => document.querySelector(`[data-line="${category}"]`)!;

describe("BudgetView (S9, T-129)", () => {
  it.each(["jaipur_proposed", "jaipur_needs_review"] as const)(
    "shows the backend's totals, and lines that add up to them: %s",
    (name) => {
      const version = goldenVersion(name);
      const budget = version.budget as ItineraryBudget;
      const { container } = renderBudget(version);

      // BUD-02, BUD-07: total, range, per person, remaining, utilisation, as sent.
      const [typical, low, high] = [...container.querySelectorAll("[data-minor]")].map((el) =>
        Number(el.getAttribute("data-minor")),
      );
      expect([typical, low, high]).toEqual([budget.typical_minor, budget.low_minor, budget.high_minor]);
      expect(minor(definition("Per person"))).toBe(budget.per_person_minor);
      const remaining = budget.remaining_minor!;
      expect(minor(definition(remaining < 0 ? "Over by" : "Left"))).toBe(Math.abs(remaining));
      expect(screen.getByRole("meter", { name: "Share of your budget" })).toHaveAttribute(
        "aria-valuenow",
        String(Math.round(budget.utilisation! * 100)),
      );

      // BUD-01: one line per §8.5 category, each as sent, and together the total.
      const shown = budget.lines!.map((l) => minor(line(l.category)));
      expect(shown).toEqual(budget.lines!.map((l) => l.amount.value!.typical_minor));
      expect(shown.reduce((a, b) => a + b, 0)).toBe(typical);
    },
  );

  it("links the pages a web price was read from (ADR 0078)", () => {
    const version = goldenVersion("jaipur_proposed");
    const page = (name: string) => ({ type: "web" as const, name, url: `https://${name}/costs`, status: "estimated" as const });
    const web = {
      type: "web" as const,
      name: "Web prices: hotels",
      status: "estimated" as const,
      retrieved_at: "2026-12-28T10:00:00Z",
      inputs: [page("one.example"), page("two.example")],
    };
    version.budget!.lines!.find((l) => l.category === "stay")!.amount.source.inputs = [web];
    renderBudget(version);

    const stay = within(line("stay") as HTMLElement);
    expect(stay.getByRole("button", { name: "Source: Web estimate · Dec 2026" })).toBeInTheDocument();
    const links = stay.getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://one.example/costs", "https://two.example/costs"]);
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer nofollow");
  });

  it("formats the total with its range and the completeness note (BUD-07)", () => {
    renderBudget(goldenVersion("jaipur_proposed"));
    expect(screen.getByText("₹36,850")).toBeInTheDocument();
    expect(screen.getByText("₹27,940")).toBeInTheDocument();
    expect(screen.getByText("₹47,410")).toBeInTheDocument();
    expect(screen.getByText("2 items have unknown costs")).toBeInTheDocument();
    expect(definition("Per person")).toHaveTextContent("₹18,425 · 2 travellers");
    expect(definition("Your budget")).toHaveTextContent("₹50,000");
    expect(definition("Left")).toHaveTextContent("₹13,150");
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuetext", "74% of ₹50,000");
  });

  it("marks an over-budget plan in words, not colour alone", () => {
    renderBudget(goldenVersion("jaipur_needs_review"));
    expect(definition("Over by")).toHaveTextContent("₹6,650");
    expect(screen.queryByText("Left", { selector: "dt" })).not.toBeInTheDocument();
    const ring = screen.getByRole("meter");
    expect(ring).toHaveAttribute("aria-valuenow", "113");
    expect(ring.querySelector("circle.stroke-coral-700")).not.toBeNull();
  });

  it("gives each line its status, formula and sources (BUD-03)", () => {
    renderBudget(goldenVersion("jaipur_proposed"));
    const stay = within(line("stay") as HTMLElement);
    expect(stay.getByRole("heading", { name: "Stay" })).toBeInTheDocument();
    expect(stay.getByText(/· Estimated/)).toBeInTheDocument();
    expect(stay.getByRole("button", { name: "Source: Calculated" })).toBeInTheDocument();
    expect(stay.getByText("nights × rooms × the stay tier's nightly rate")).toBeInTheDocument();
    expect(stay.getByText("Travelmet cost index — Jaipur")).toBeInTheDocument();
    expect(stay.getByRole("button", { name: /^Source: Estimate/ })).toBeInTheDocument();

    // A provider's badge says its name, so the name isn't repeated beside it.
    const transport = within(line("transport") as HTMLElement);
    expect(transport.getByRole("button", { name: "Source: OSRM" })).toHaveTextContent(/^OSRM$/);
    expect(transport.getAllByText("OSRM")).toHaveLength(1);

    const activities = within(line("activities") as HTMLElement);
    expect(activities.getByText(/plus 2 items with unknown costs/)).toBeInTheDocument();
    expect(line("stay")).toHaveTextContent("49%"); // ₹18,000 of ₹36,850
  });

  it("shows a line with no price at all as unavailable, with its reason, never as zero", () => {
    const version = goldenVersion("jaipur_proposed");
    const budget = version.budget!;
    const lines = budget.lines!.map((l) =>
      l.category === "activities"
        ? {
            ...l,
            amount: {
              value: null,
              source: {
                type: "unavailable" as const,
                name: "Calculated by Travelmet",
                status: "unavailable" as const,
                reason: "no_price_data",
              },
            },
          }
        : l,
    );
    renderBudget({ ...version, budget: { ...budget, lines } });
    const activities = line("activities") as HTMLElement;
    expect(activities).toHaveTextContent("— Unavailable");
    expect(activities).toHaveTextContent("No price data for this item");
    expect(activities.querySelector("[data-minor]")).toBeNull();
    expect(within(activities).getByRole("button", { name: "Unavailable: No price data for this item" })).toBeInTheDocument();
    expect(within(activities).queryByRole("button", { name: /^Source:/ })).not.toBeInTheDocument();
  });

  it("shows the rate and date a converted budget used (S9)", () => {
    const version = goldenVersion("jaipur_proposed");
    renderBudget({
      ...version,
      fx: {
        from: "INR",
        to: "USD",
        rate: "0.01198",
        rate_date: "2026-12-21",
        source: { type: "api_live", name: "Frankfurter", status: "verified" },
      },
    });
    expect(screen.getByText("1 INR = 0.01198 USD")).toBeInTheDocument();
    expect(screen.getByText(/the rate of Dec 21, 2026/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Source: Frankfurter" })).toBeInTheDocument();
  });

  it("says so when there was no rate, and doesn't compare", () => {
    const version = goldenVersion("jaipur_proposed");
    const budget = { ...version.budget!, remaining_minor: null, utilisation: null };
    renderBudget(
      {
        budget,
        fx: {
          from: "INR",
          to: "USD",
          rate: null,
          source: { type: "unavailable", name: "Frankfurter", status: "unavailable", reason: "provider_timeout" },
        },
      },
      jaipurTrip({ budget: { amount_minor: 60_000, currency: "USD" } }),
    );
    expect(screen.getByText(/conversion to USD is unavailable/)).toBeInTheDocument();
    expect(definition("Left")).toHaveTextContent("Can't compare: currency conversion unavailable");
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  });

  it("says plainly when nothing was converted", () => {
    renderBudget(goldenVersion("jaipur_proposed"));
    expect(screen.getByText("All prices in INR; nothing was converted.")).toBeInTheDocument();
  });

  it("explains every label it uses", () => {
    renderBudget(goldenVersion("jaipur_proposed"));
    const legend = screen.getByRole("region", { name: "What the labels mean" });
    for (const label of ["Calculated", "Estimate", "Provider", "Unavailable"]) {
      expect(within(legend).getByText(label)).toBeInTheDocument();
    }
  });

  it("can't estimate a Map-only trip, and guesses nothing (§8.7)", () => {
    const { container } = renderBudget({ budget: null, fx: null });
    expect(screen.getByRole("heading", { name: "We can't estimate this trip's cost" })).toBeInTheDocument();
    expect(container.querySelector("[data-minor]")).toBeNull();
  });
});

describe("the Budget view in the workspace", () => {
  afterEach(() => vi.restoreAllMocks());

  const workspace = () =>
    render(
      <TooltipProvider>
        <ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />
      </TooltipProvider>,
    );

  it("is a view of its own on smaller screens, and the meter opens it", () => {
    workspace();
    expect(screen.queryByRole("region", { name: "Budget" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Budget" }));
    expect(screen.getByRole("region", { name: "Budget" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Days", hidden: true })).not.toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Itinerary" }));
    expect(screen.queryByRole("region", { name: "Budget" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "See the breakdown" }));
    expect(screen.getByRole("button", { name: "Budget" })).toHaveAttribute("aria-pressed", "true");
  });

  it("sits beside the days on desktop, in place of the map", async () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query) =>
        ({
          matches: query === "(min-width: 1280px)",
          media: query,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    );
    workspace();
    const views = screen.getByRole("group", { name: "View" });
    expect(within(views).getAllByRole("button").map((b) => b.textContent)).toEqual(["Map", "Budget"]);
    expect(await screen.findByRole("region", { name: "Map" }, LAZY)).toBeInTheDocument();

    fireEvent.click(within(views).getByRole("button", { name: "Budget" }));
    expect(screen.getByRole("region", { name: "Budget" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Map" })).not.toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Days" })).toBeVisible();
  });
});
