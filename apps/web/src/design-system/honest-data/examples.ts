import type { Issue, Money, SourceRef } from "@/lib/api/generated";

import type { SourceKind } from "./source";

/**
 * One example of every §14 honest-data state. The styleguide shows them and the
 * component tests go through them, so a state can't be added to one and forgotten
 * in the other.
 */
export const SOURCE_EXAMPLES: Record<SourceKind, SourceRef> = {
  sourced: {
    type: "osm",
    name: "OpenStreetMap",
    status: "verified",
    retrieved_at: "2027-01-03T10:00:00Z",
    licence: "ODbL",
    attribution: "© OpenStreetMap contributors",
  },
  estimate: {
    type: "cost_index",
    name: "Travelmet cost index — Jaipur",
    status: "estimated",
    reviewed_at: "2026-12-20",
  },
  forecast: { type: "api_live", name: "Open-Meteo", status: "forecast", retrieved_at: "2027-01-03T10:00:00Z" },
  typical: { type: "api_live", name: "Open-Meteo", status: "historical", licence: "CC BY 4.0" },
  calculated: { type: "derived", name: "Calculated by Travelmet", status: "estimated" },
  user: { type: "user_input", name: "You", status: "estimated" },
  ai: { type: "llm_generated", name: "Planner", status: "estimated" },
  unavailable: { type: "unavailable", name: "Entry fee", status: "unavailable", reason: "no_fee_data" },
};

export const RANGE_EXAMPLES: Record<"range" | "single", Money> = {
  range: { low_minor: 2_794_000, typical_minor: 3_685_000, high_minor: 4_741_000, currency: "INR" },
  single: { low_minor: 50_000, typical_minor: 50_000, high_minor: 50_000, currency: "INR" },
};

export const ISSUE_EXAMPLES: Record<"critical" | "warning" | "info", Issue> = {
  critical: {
    check: "budget",
    severity: "critical",
    message: "The typical cost, about INR 56,650, is over the budget of INR 50,000",
  },
  warning: {
    check: "meal_period",
    severity: "warning",
    day: 2,
    message: "Day 2 has no dinner slot; the nearest restaurant is 1.1 km away.",
  },
  info: {
    check: "budget",
    severity: "info",
    message: "The budget wasn't checked: there are no prices for this destination",
  },
};
