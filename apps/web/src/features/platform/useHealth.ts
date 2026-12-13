import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { HealthResponse } from "@/lib/api/generated";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => apiFetch<HealthResponse>("/health"),
  });
}
