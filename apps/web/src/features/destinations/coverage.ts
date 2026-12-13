import type { BadgeVariant } from "./badge-variant";
import type { Coverage } from "@/lib/api/generated";

export type CoverageTier = Coverage["tier"];

/** TRIP-08: each coverage tier, named and explained before the user submits (§8.7). */
export const COVERAGE: Record<CoverageTier, { label: string; meaning: string; variant: BadgeVariant }> = {
  curated: {
    label: "Curated",
    meaning: "Full plan: itinerary, map, routes, weather and cost estimates.",
    variant: "success",
  },
  map_only: {
    label: "Map-only",
    meaning: "Itinerary, map, routes and weather. Prices are unavailable, so the budget can't be estimated.",
    variant: "info",
  },
  insufficient: {
    label: "Insufficient",
    meaning: "Too little map data to plan here. You can save the trip, but not generate a plan.",
    variant: "warning",
  },
  unchecked: {
    label: "Not curated",
    meaning:
      "We have no curated prices here, so cost estimates won't be available. Map coverage is checked when you create the trip.",
    variant: "sand",
  },
};
