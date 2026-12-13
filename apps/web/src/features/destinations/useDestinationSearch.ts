import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { DestinationSearchResponse } from "@/lib/api/generated";

import { useDebouncedValue } from "./useDebouncedValue";

/** Wait for a pause in typing before searching (§16.3: autocomplete is debounced client-side). */
export const SEARCH_DEBOUNCE_MS = 300;
/** The API returns nothing for shorter queries, so don't ask. */
export const MIN_QUERY_LENGTH = 2;

export function normaliseQuery(text: string): string {
  return text.trim().replace(/\s+/g, " ");
}

/** Destination autocomplete (DATA-01, T-108). Results are cached per query for the session. */
export function useDestinationSearch(text: string) {
  const query = useDebouncedValue(normaliseQuery(text), SEARCH_DEBOUNCE_MS);
  const enabled = query.length >= MIN_QUERY_LENGTH;
  const result = useQuery({
    queryKey: ["destinations", "search", query.toLowerCase()],
    queryFn: ({ signal }) =>
      apiFetch<DestinationSearchResponse>(
        `/destinations/search?${new URLSearchParams({ q: query })}`,
        { signal },
      ),
    enabled,
    staleTime: 10 * 60_000,
    // The API already retries Photon; retrying here would only multiply requests.
    retry: false,
    placeholderData: keepPreviousData,
  });
  // True while the user is still typing: the shown results are for an older query.
  const settling = normaliseQuery(text) !== query;
  return { ...result, query, enabled, settling };
}
