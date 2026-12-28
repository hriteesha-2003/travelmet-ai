import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { TripLimits } from "@/lib/api/generated";

import { LIMITS } from "./rules";

/**
 * The longest trip this server plans (D-24, TRIP-10, T-215): 7 days, or 14 once long
 * trips are switched on after a documented evaluation run. Until the API answers, or
 * if it can't, the form keeps P0's 7, the limit the server applies when it is off.
 */
export function useMaxDays(): number {
  const limits = useQuery({
    queryKey: ["trip-limits"],
    queryFn: ({ signal }) => apiFetch<TripLimits>("/trips/limits", { signal }),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  return limits.data?.max_days ?? LIMITS.maxDays;
}
