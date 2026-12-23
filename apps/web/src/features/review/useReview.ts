import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { Job, JobAccepted, ReviewRequest, Trip, VersionRead } from "@/lib/api/generated";

/** How often a running review job is checked; S7 wants the outcome within seconds. */
export const JOB_POLL_MS = 1000;

const TERMINAL: ReadonlySet<Job["status"]> = new Set(["succeeded", "failed", "cancelled"]);

export const isTerminal = (job: Job | undefined) => job !== undefined && TERMINAL.has(job.status);

export function useTrip(tripId: string) {
  return useQuery({
    queryKey: ["trip", tripId],
    queryFn: ({ signal }) => apiFetch<Trip>(`/trips/${tripId}`, { signal }),
  });
}

export function useVersion(versionId: string | null | undefined) {
  return useQuery({
    queryKey: ["version", versionId],
    queryFn: ({ signal }) => apiFetch<VersionRead>(`/versions/${versionId}`, { signal }),
    enabled: Boolean(versionId),
  });
}

/** `POST /versions/{id}/review` (§12.2): 202 with the `resume_review` job to follow. */
export function useSubmitReview(versionId: string) {
  return useMutation({
    mutationFn: (body: ReviewRequest) =>
      apiFetch<JobAccepted>(`/versions/${versionId}/review`, {
        method: "POST",
        body: JSON.stringify(body),
      }),
  });
}

/**
 * Follows a job until it ends, reading its events from `GET /jobs/{id}` (the polling
 * fallback of T-120; one short job needs no stream). When it ends, the trip and
 * version are read again so the page shows their new status.
 */
export function useFollowJob(jobId: string | null, { tripId, versionId }: { tripId: string; versionId: string }) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: async ({ signal }) => {
      const job = await apiFetch<Job>(`/jobs/${jobId}`, { signal });
      if (isTerminal(job)) {
        void queryClient.invalidateQueries({ queryKey: ["version", versionId] });
        void queryClient.invalidateQueries({ queryKey: ["trip", tripId] });
        void queryClient.invalidateQueries({ queryKey: ["trips"] });
      }
      return job;
    },
    enabled: jobId !== null,
    refetchInterval: (query) => (isTerminal(query.state.data) ? false : JOB_POLL_MS),
  });
}

/** The job's own words for how it ended: "Plan approved", "Plan rejected", or its error. */
export function outcomeOf(job: Job): string | null {
  if (job.status === "succeeded") {
    const done = job.events.filter((e) => e.type === "job.succeeded").at(-1);
    return done?.message ?? "Done";
  }
  if (job.status === "failed" || job.status === "cancelled") {
    return job.error?.message ?? "We couldn't record your decision. Please try again.";
  }
  return null;
}
