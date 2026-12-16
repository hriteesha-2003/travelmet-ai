import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { Coverage, DestinationSuggestion } from "@/lib/api/generated";

/**
 * TRIP-08 / §8.7: search results only know whether a place is Curated. Once the user
 * picks a place that isn't, this asks the API to count its OpenStreetMap places, which
 * decides Map-only or Insufficient. The API caches the answer (and reuses it when the
 * plan is generated), so picking the same place again is instant.
 */
export function useCoverageCheck(place: DestinationSuggestion | null) {
  const needed = place !== null && place.coverage.tier === "unchecked";
  const query = useQuery({
    queryKey: ["coverage", place?.lat, place?.lon, place?.country_code],
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({
        lat: String(place!.lat),
        lon: String(place!.lon),
      });
      if (place!.country_code) params.set("country_code", place!.country_code);
      return apiFetch<Coverage>(`/destinations/coverage?${params}`, { signal });
    },
    enabled: needed,
    staleTime: 60 * 60 * 1000,
    retry: false, // the API already retried Overpass; "unchecked" is an honest answer
  });
  return {
    /** The place with its checked coverage, once known. */
    place:
      place && needed && query.data
        ? { ...place, coverage: query.data }
        : place,
    checking: needed && query.isFetching,
  };
}
