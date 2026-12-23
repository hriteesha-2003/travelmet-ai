import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { VersionRead } from "@/lib/api/generated";

/** One itinerary version (`GET /versions/{id}`); idle until there is an id. */
export function useVersion(versionId: string | null | undefined) {
  return useQuery({
    queryKey: ["version", versionId],
    queryFn: ({ signal }) => apiFetch<VersionRead>(`/versions/${versionId}`, { signal }),
    enabled: Boolean(versionId),
  });
}
