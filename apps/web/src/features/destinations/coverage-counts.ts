import type { Coverage } from "@/lib/api/generated";

/** "64 sights and 120 places to eat on OpenStreetMap within 10 km": why a tier was given. */
export function coverageCounts(coverage: Coverage): string | null {
  const counts = coverage.counts;
  if (!counts) return null;
  const km = Math.round(counts.radius_m / 1000);
  const plural = (n: number, one: string, many: string) =>
    `${n} ${n === 1 ? one : many}`;
  return `${plural(counts.attractions, "sight", "sights")} and ${plural(counts.food, "place", "places")} to eat on OpenStreetMap within ${km} km.`;
}
