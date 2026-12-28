import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import type { Issue } from "@/lib/api/generated";

import { CompletenessNote } from "./CompletenessNote";
import { CoverageBanner } from "./CoverageBanner";
import { ISSUE_EXAMPLES, RANGE_EXAMPLES, SOURCE_EXAMPLES } from "./examples";
import { IssueCallout } from "./IssueCallout";
import { byConcern } from "./issues";
import { RangeValue } from "./RangeValue";
import type { SourceKind } from "./source";
import { FactValue, SourceBadge, UnavailableValue } from "./SourceBadge";

// T-133 check: a component test for every §14 honest-data state.

const withTooltips = (ui: ReactNode) => render(<TooltipProvider>{ui}</TooltipProvider>);
const tooltip = async () => (await screen.findAllByRole("tooltip"))[0]!;

describe("SourceBadge: every state (§14)", () => {
  const LABELS: Record<SourceKind, string> = {
    sourced: "OpenStreetMap", // the provider's name
    estimate: "Estimate · Dec 2026", // with the month it was reviewed
    forecast: "Forecast",
    typical: "Typical for these dates",
    calculated: "Calculated",
    user: "Your estimate",
    ai: "AI-written",
    unavailable: "Unavailable",
  };

  it("covers all eight states", () => {
    expect(Object.keys(SOURCE_EXAMPLES).sort()).toEqual(Object.keys(LABELS).sort());
  });

  it.each(Object.entries(LABELS) as [SourceKind, string][])("%s says “%s”, with an icon", (kind, text) => {
    withTooltips(<SourceBadge source={SOURCE_EXAMPLES[kind]} />);
    const badge = screen.getByRole("button", { name: `Source: ${text}` });
    expect(badge).toHaveTextContent(text); // words, so colour is never the only signal
    expect(badge).toHaveAttribute("data-source", kind);
    expect(badge.querySelector("[aria-hidden='true'] svg")).not.toBeNull();
  });

  it("shows the full SourceRef on focus: provider, date, licence", async () => {
    withTooltips(<SourceBadge source={SOURCE_EXAMPLES.sourced} />);
    fireEvent.focus(screen.getByRole("button", { name: "Source: OpenStreetMap" }));
    const tip = await tooltip();
    expect(tip).toHaveTextContent("Source: OpenStreetMap");
    expect(tip).toHaveTextContent("Retrieved Jan 3, 2027");
    expect(tip).toHaveTextContent("Licence: ODbL");
    expect(tip).toHaveTextContent("© OpenStreetMap contributors");
  });

  it("opens on a tap too, and Escape closes it", async () => {
    withTooltips(<SourceBadge source={SOURCE_EXAMPLES.estimate} />);
    const badge = screen.getByRole("button", { name: /^Source: Estimate/ });
    fireEvent.pointerDown(badge, { pointerType: "touch" });
    fireEvent.click(badge);
    expect(await tooltip()).toHaveTextContent("Reviewed Dec 20, 2026");

    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });
});

describe("Unavailable value (§14)", () => {
  it("is a dash and “Unavailable”, with its reason in its name and on tap, never a zero", async () => {
    withTooltips(<UnavailableValue source={SOURCE_EXAMPLES.unavailable} />);
    const value = screen.getByRole("button", { name: "Unavailable: No entry-fee data for this place" });
    expect(value).toHaveTextContent("— Unavailable");
    expect(value).toHaveClass("text-ink-600");
    expect(value.textContent).not.toMatch(/\d/);

    fireEvent.click(value);
    expect(await tooltip()).toHaveTextContent("No entry-fee data for this place");
  });

  it("is plain text without a source", () => {
    render(<UnavailableValue />);
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("stands alone in a field with no value: one Unavailable, not two", () => {
    withTooltips(
      <FactValue fact={{ value: null, source: SOURCE_EXAMPLES.unavailable }}>{(v: number) => v}</FactValue>,
    );
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Source: Unavailable" })).not.toBeInTheDocument();
  });

  it("gives a field with a value its source badge", () => {
    withTooltips(<FactValue fact={{ value: 90, source: SOURCE_EXAMPLES.calculated }}>{(v) => `${v} min`}</FactValue>);
    expect(screen.getByText("90 min")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Source: Calculated" })).toBeInTheDocument();
  });
});

describe("Range value (§14)", () => {
  it("shows the typical amount, then low–high in smaller secondary text", () => {
    const { container } = render(<RangeValue value={RANGE_EXAMPLES.range} size="h3" />);
    const typical = screen.getByText("₹36,850");
    expect(typical).toHaveClass("tabular", "text-h3");
    const range = typical.nextElementSibling!;
    expect(range).toHaveClass("text-caption", "text-ink-600");
    expect(range).toHaveTextContent("range ₹27,940– to ₹47,410");
    expect([...container.querySelectorAll("[data-minor]")].map((el) => el.getAttribute("data-minor"))).toEqual([
      "3685000",
      "2794000",
      "4741000",
    ]);
  });

  it("shows the typical amount alone when there is no range", () => {
    const { container } = render(<RangeValue value={RANGE_EXAMPLES.single} />);
    expect(container).toHaveTextContent(/^₹500$/);
  });
});

describe("Completeness note (§14, BUD-07)", () => {
  it.each([
    [2, "2 items have unknown costs"],
    [1, "1 item has unknown costs"],
  ])("%i unknown: “%s”", (count, text) => {
    render(<CompletenessNote count={count} />);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("says nothing when everything has a price", () => {
    const { container } = render(<CompletenessNote count={0} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Coverage banner (§14, §8.7)", () => {
  it.each([
    ["curated", "Curated", "Full plan: itinerary, map, routes, weather and cost estimates."],
    ["map_only", "Map-only", "Prices are unavailable, so the budget can't be estimated."],
    ["insufficient", "Insufficient", "Too little map data to plan here."],
    ["unchecked", "Not curated", "Map coverage couldn't be checked yet"],
  ] as const)("%s is named and explained", (tier, label, meaning) => {
    const { container } = render(<CoverageBanner tier={tier} />);
    expect(container.firstElementChild).toHaveAttribute("data-coverage", tier);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(container).toHaveTextContent(meaning);
  });

  it("says when a Map-only place is priced from the web (ADR 0078)", () => {
    const { container } = render(<CoverageBanner tier="map_only" webPrices />);
    expect(container).toHaveTextContent("Costs are estimated from prices found on the web");
    expect(container).not.toHaveTextContent("Prices are unavailable");
  });

  it("names where can be planned when a place is Insufficient", () => {
    render(
      <CoverageBanner
        tier="insufficient"
        supported={[
          { slug: "kolkata", name: "Kolkata", country: "India" },
          { slug: "singapore", name: "Singapore", country: "Singapore" },
        ]}
      />,
    );
    expect(screen.getByText("Fully supported destinations: Kolkata, Singapore.")).toBeInTheDocument();
  });

  it("adds the counts behind a tier, and lists nothing for other tiers", () => {
    const { container } = render(
      <CoverageBanner
        tier="map_only"
        detail="42 sights and 87 places to eat on OpenStreetMap within 5 km."
        supported={[{ slug: "jaipur", name: "Jaipur", country: "India" }]}
      />,
    );
    expect(container).toHaveTextContent("42 sights and 87 places to eat");
    expect(container).not.toHaveTextContent("Fully supported");
  });
});

describe("Issue callout (§14, S7)", () => {
  it.each([
    ["critical", "Critical", "border-coral-700/50"],
    ["warning", "Warning", "border-amber-500/50"],
    ["info", "Note", "border-sky-500/40"],
  ] as const)("%s: coloured, and says so in words", (severity, word, border) => {
    const { container } = render(<IssueCallout issue={ISSUE_EXAMPLES[severity]} />);
    const callout = container.firstElementChild!;
    expect(callout).toHaveAttribute("data-severity", severity);
    expect(callout).toHaveClass(border);
    expect(callout).toHaveTextContent(new RegExp(`^${word}`));
    expect(callout).toHaveTextContent(ISSUE_EXAMPLES[severity].message);
  });

  it("names the check and the affected day", () => {
    const { container } = render(<IssueCallout issue={ISSUE_EXAMPLES.warning} />);
    const title = within(container.firstElementChild as HTMLElement).getByText(/^Warning/);
    expect(title).toHaveTextContent("Warning · : Meals · , Day 2");
  });

  it("leaves the day out where the day is already the heading", () => {
    const { container } = render(<IssueCallout issue={ISSUE_EXAMPLES.warning} showDay={false} />);
    expect(container).not.toHaveTextContent("Day 2 ·");
    expect(container.querySelector("p")).toHaveTextContent(/Meals$/);
  });

  it("orders issues worst first, then by day, trip-wide before a day's", () => {
    const day1: Issue = { ...ISSUE_EXAMPLES.warning, day: 1 };
    const sorted = [ISSUE_EXAMPLES.info, ISSUE_EXAMPLES.warning, day1, ISSUE_EXAMPLES.critical].sort(byConcern);
    expect(sorted.map((i) => [i.severity, i.day ?? null])).toEqual([
      ["critical", null],
      ["warning", 1],
      ["warning", 2],
      ["info", null],
    ]);
  });
});
