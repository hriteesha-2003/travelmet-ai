import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { SupportedDestination } from "@/lib/api/generated";

/** The curated destinations (§8.6), which an Insufficient trip suggests instead (§8.7). */
export function useSupportedDestinations(enabled = true) {
  return useQuery({
    queryKey: ["destinations", "supported"],
    queryFn: ({ signal }) => apiFetch<SupportedDestination[]>("/destinations/supported", { signal }),
    enabled,
    staleTime: 24 * 60 * 60 * 1000, // they change with a deploy, not during a visit
  });
}
