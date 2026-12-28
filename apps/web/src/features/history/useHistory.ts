import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { apiFetch } from "@/lib/api/client";
import type { VersionList, VersionRead } from "@/lib/api/generated";

/** `GET /trips/{id}/versions`: newest first, each with what it changed (S12). */
export function useVersionHistory(tripId: string) {
  return useQuery({
    queryKey: ["versions", tripId],
    queryFn: ({ signal }) => apiFetch<VersionList>(`/trips/${tripId}/versions`, { signal }),
  });
}

/**
 * `POST /versions/{id}/restore` (T-209, ITIN-06): the earlier plan, exactly, as a new
 * version. It goes to review like any new plan, so that is where this leads.
 */
export function useRestoreVersion(tripId: string) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: (versionId: string) => apiFetch<VersionRead>(`/versions/${versionId}/restore`, { method: "POST" }),
    onSuccess: (restored) => {
      queryClient.setQueryData(["version", restored.id], restored);
      void queryClient.invalidateQueries({ queryKey: ["versions", tripId] });
      void queryClient.invalidateQueries({ queryKey: ["trip", tripId] });
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
      navigate(`/trips/${tripId}/review`);
    },
  });
}
