// Share links and exports (UC-10, ITIN-07, ITIN-08, T-408).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, apiFetch, apiFile } from "@/lib/api/client";
import type { ShareLink, SharedPlan } from "@/lib/api/generated";

/** Where a share link opens: the public S13 page. */
export const sharedPath = (token: string) => `/shared/${token}`;

/** The link to give people: this site's address and the page. */
export const shareUrl = (token: string) => new URL(sharedPath(token), window.location.origin).href;

/** The page to print or save as a PDF (ADR 0065: the browser makes the PDF). */
export const printPath = (tripId: string) => `/trips/${tripId}/print`;

const linkKey = (tripId: string) => ["share", tripId] as const;

/** The trip's link, or nulls while it isn't shared (`GET /trips/{id}/share`). */
export function useShareLink(tripId: string, enabled = true) {
  return useQuery({
    queryKey: linkKey(tripId),
    queryFn: ({ signal }) => apiFetch<ShareLink>(`/trips/${tripId}/share`, { signal }),
    enabled,
  });
}

/** Make the trip's link, or stop sharing it: the answer replaces what is shown. */
export function useShareActions(tripId: string) {
  const queryClient = useQueryClient();
  const show = (link: ShareLink) => queryClient.setQueryData(linkKey(tripId), link);
  const create = useMutation({
    mutationFn: () => apiFetch<ShareLink>(`/trips/${tripId}/share`, { method: "POST" }),
    onSuccess: show,
  });
  const stop = useMutation({
    mutationFn: () => apiFetch<null>(`/trips/${tripId}/share`, { method: "DELETE" }),
    onSuccess: () => show({ token: null, created_at: null }),
  });
  return { create, stop };
}

const gone = (error: unknown) => error instanceof ApiError && error.status === 404;

/** A shared trip, for anyone with its link. A link that leads nowhere isn't asked twice. */
export function useSharedTrip(token: string) {
  return useQuery({
    queryKey: ["shared", token],
    queryFn: ({ signal }) => apiFetch<SharedPlan>(`/shared/${encodeURIComponent(token)}`, { signal }),
    retry: (failures, error) => !gone(error) && failures < 1,
  });
}

/** Saves a version as an .ics file (ITIN-08), as the browser's own download. */
export async function downloadCalendar(versionId: string): Promise<void> {
  const { blob, name } = await apiFile(`/versions/${versionId}/export.ics`);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name ?? "trip.ics";
  document.body.append(link);
  link.click();
  link.remove();
  // Some browsers read the file after click() returns: revoke the address later.
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
