import type { Issue } from "@/lib/api/generated";

/** The §10.4 checks, as a person would name them. */
export const CHECK_LABEL: Record<Issue["check"], string> = {
  invalid_place_id: "Unknown place",
  schema: "Missing details",
  consistency: "Consistency",
  duplicate_attraction: "Repeated place",
  budget: "Budget",
  schedule_feasibility: "Schedule",
  excessive_travel: "Travel time",
  opening_hours: "Opening hours",
  meal_period: "Meals",
  why_line: "Why this stop",
};

export const SEVERITY_ORDER: Record<Issue["severity"], number> = { critical: 0, warning: 1, info: 2 };

/** Worst first, then by day, trip-wide ones before a day's. */
export const byConcern = (a: Issue, b: Issue) =>
  SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] || (a.day ?? 0) - (b.day ?? 0);
