import type { DestinationSuggestion } from "@/lib/api/generated";

/** "Jaipur, Rajasthan, India": region and country tell namesakes apart. */
export function placeLabel(place: DestinationSuggestion): string {
  return [place.name, place.region, place.country].filter(Boolean).join(", ");
}
