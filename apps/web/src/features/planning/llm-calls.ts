import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { JobLlmCalls, LlmSummary } from "@/lib/api/generated";
import { count, seconds } from "@/lib/format";

/** A job's model calls and their totals (PLAT-04, T-403). */
export function useLlmCalls(jobId: string) {
  return useQuery({
    queryKey: ["job-llm-calls", jobId],
    queryFn: ({ signal }) => apiFetch<JobLlmCalls>(`/jobs/${jobId}/llm-calls`, { signal }),
  });
}

/** "2 calls · 2,400 tokens in, 750 out · 28.0 s": tokens only as the provider reported them. */
export function callsLine(summary: LlmSummary): string {
  const calls = `${summary.calls} ${summary.calls === 1 ? "call" : "calls"}`;
  const tokens =
    summary.calls_without_tokens === summary.calls
      ? "tokens not reported"
      : `${count(summary.input_tokens)} tokens in, ${count(summary.output_tokens)} out`;
  return `${calls} · ${tokens} · ${seconds(summary.latency_ms)}`;
}
