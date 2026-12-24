import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { CheapestPlan } from "@/lib/api/generated";

import type { StayTier } from "./rules";

export type CheapestQuery = { slug: string; days: number; travellers: number; stayTier: StayTier };

/** The cheapest plan a curated destination allows (T-106), or nothing to ask yet. */
export function useCheapestPlan(query: CheapestQuery | null) {
  return useQuery({
    queryKey: ["cheapest-plan", query],
    queryFn: () => {
      const q = query!;
      const params = new URLSearchParams({
        slug: q.slug,
        days: String(q.days),
        travellers: String(q.travellers),
        stay_tier: q.stayTier,
      });
      return apiFetch<CheapestPlan>(`/destinations/cheapest-plan?${params.toString()}`);
    },
    enabled: query !== null,
    staleTime: 60 * 60_000,
  });
}
