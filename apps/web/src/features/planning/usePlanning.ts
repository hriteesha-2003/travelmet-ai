import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";

import { ApiError, apiFetch } from "@/lib/api/client";
import type { Job, JobAccepted, JobEvent, RegenerateRequest } from "@/lib/api/generated";

import { followJob } from "./follow-job";
import { progressOf } from "./stages";

export const planningPath = (tripId: string, jobId: string) => `/trips/${tripId}/planning/${jobId}`;

/**
 * A job's progress from its events (PLAN-07). Mount it once per job (key the
 * component by job id): it streams from the first event and stops at the end.
 */
export function useJobProgress(jobId: string) {
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [polling, setPolling] = useState(false);
  const queryClient = useQueryClient();

  useEffect(() => {
    const controller = new AbortController();
    followJob(jobId, {
      signal: controller.signal,
      onEvents: (fresh) => setEvents((seen) => [...seen, ...fresh]),
      onMode: (mode) => setPolling(mode === "polling"),
    })
      .then((ended) => {
        setJob(ended);
        // The trip's status changed (in_review, or back to draft).
        void queryClient.invalidateQueries({ queryKey: ["trips"] });
        void queryClient.invalidateQueries({ queryKey: ["trip", ended.trip_id] });
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) setError(caught);
      });
    return () => controller.abort();
  }, [jobId, queryClient]);

  const progress = useMemo(() => progressOf(events), [events]);
  return { progress, job, error, polling };
}

/**
 * The job a 409 `job_active` names: the trip is already being planned (§13.4). Not
 * an assistant answer (T-303): that is no plan to follow, so its message is shown.
 */
function activeJobOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "job_active") return null;
  const { job_id: jobId, type } = error.details;
  return type !== "assistant" && typeof jobId === "string" ? jobId : null;
}

/**
 * `POST /trips/{id}/generate`, then to the planning screen. If the trip is already
 * being planned, that job is followed instead of failing. With a day, that day is
 * planned again instead (`POST /trips/{id}/regenerate`, T-205): pins and the other
 * days stay. With a modifier, every day is, for that wish (T-206).
 */
export type Modifier = NonNullable<RegenerateRequest["modifier"]>;
export type PlanAgain = { day: number } | { modifier: Modifier };

export function useStartPlanning(tripId: string, { replace = false }: { replace?: boolean } = {}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (change?: PlanAgain) => {
      try {
        const accepted =
          change === undefined
            ? await apiFetch<JobAccepted>(`/trips/${tripId}/generate`, { method: "POST" })
            : await apiFetch<JobAccepted>(`/trips/${tripId}/regenerate`, {
                method: "POST",
                body: JSON.stringify(
                  "day" in change
                    ? { scope: "day", target: change.day }
                    : { scope: "trip", modifier: change.modifier },
                ),
              });
        return accepted.job_id;
      } catch (error) {
        const active = activeJobOf(error);
        if (active) return active;
        throw error;
      }
    },
    onSuccess: (jobId) => {
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
      navigate(planningPath(tripId, jobId), { replace });
    },
  });
}

/** What to tell the user when planning couldn't start (§17 wording comes from the API). */
export function startError(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

/**
 * `POST /jobs/{id}/cancel` (T-208, PLAN-10). A queued job ends at once; a running one
 * stops after the stage it is on, and its stream then ends with `job.cancelled`.
 */
export function useCancelPlanning(jobId: string) {
  return useMutation({
    mutationFn: () => apiFetch<Job>(`/jobs/${jobId}/cancel`, { method: "POST" }),
  });
}
