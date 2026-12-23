import type { BadgeVariant } from "@/design-system/honest-data/badge-variant";
import type { Coverage } from "@/lib/api/generated";

export type CoverageTier = Coverage["tier"];

/** TRIP-08: each coverage tier, named and explained before the user submits (§8.7). */
export const COVERAGE: Record<
  CoverageTier,
  { label: string; meaning: string; variant: BadgeVariant }
> = {
  curated: {
    label: "Curated",
    meaning: "Full plan: itinerary, map, routes, weather and cost estimates.",
    variant: "success",
  },
  map_only: {
    label: "Map-only",
    meaning:
      "Itinerary, map, routes and weather. Prices are unavailable, so the budget can't be estimated.",
    variant: "info",
  },
  insufficient: {
    label: "Insufficient",
    meaning:
      "Too little map data to plan here. You can save the trip, but a plan can't be made for it.",
    variant: "warning",
  },
  unchecked: {
    label: "Not curated",
    meaning:
      "No curated prices here, so costs won't be estimated. Map coverage couldn't be checked yet; it's checked again when your plan is made.",
    variant: "sand",
  },
};
