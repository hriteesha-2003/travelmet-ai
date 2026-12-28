import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { Trip, TripPage } from "@/lib/api/generated";

export type TripGroup = Trip["group"];

/** Tabs in TRIP-04 order (ADR 0005: drafts sit in Upcoming). */
export const GROUPS: { value: TripGroup; label: string }[] = [
  { value: "upcoming", label: "Upcoming" },
  { value: "in_review", label: "In review" },
  { value: "past", label: "Past" },
];

export const PAGE_SIZE = 20;

/** One group of the user's trips, a page at a time (TRIP-04, cursor-paginated). */
export function useTrips(group: TripGroup) {
  return useInfiniteQuery({
    queryKey: ["trips", group],
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({ group, limit: String(PAGE_SIZE) });
      if (pageParam) params.set("cursor", pageParam);
      return apiFetch<TripPage>(`/trips?${params}`, { signal });
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

/** One trip (`GET /trips/{id}`). */
export function useTrip(tripId: string) {
  return useQuery({
    queryKey: ["trip", tripId],
    queryFn: ({ signal }) => apiFetch<Trip>(`/trips/${tripId}`, { signal }),
  });
}
