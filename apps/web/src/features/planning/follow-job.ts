import { ApiError, apiFetch, apiStream } from "@/lib/api/client";
import type { Job, JobEvent } from "@/lib/api/generated";

import { readSse } from "./sse";

/** §13.1: SSE first; after repeated stream failures, poll `GET /jobs/{id}` every 3 s. */
export const RETRY_MS = 3000;
export const POLL_MS = 3000;
export const STREAM_FAILURES_BEFORE_POLLING = 2;

const TERMINAL_EVENTS: ReadonlySet<JobEvent["type"]> = new Set([
  "job.awaiting_review",
  "job.succeeded",
  "job.failed",
  "job.cancelled",
]);
const TERMINAL_STATUS: ReadonlySet<Job["status"]> = new Set(["succeeded", "failed", "cancelled"]);

export interface FollowOptions {
  /** New events, in seq order, each delivered once. */
  onEvents: (events: JobEvent[]) => void;
  /** Called with "polling" once the stream has failed too often. */
  onMode?: (mode: "stream" | "polling") => void;
  signal: AbortSignal;
  retryMs?: number;
  pollMs?: number;
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason);
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), reject(signal.reason)), { once: true });
  });
}

/** Errors that no retry can fix: the job isn't the user's, or the request was cancelled. */
function fatal(error: unknown, signal: AbortSignal): boolean {
  return signal.aborted || (error instanceof ApiError && (error.status === 404 || error.status === 401));
}

/**
 * Follows a job's events until it ends, then resolves with the job (its status,
 * error and result: the job document holds the outcome, ADR 0012).
 *
 * The stream resumes from the last seq seen (`Last-Event-ID`), and every event is
 * delivered once, whether it came from the stream or a poll. After a stream ends or
 * drops, the job is read once (`?after=` the last seq), which also catches up on
 * anything missed; if it is still going, the stream is opened again.
 */
export async function followJob(jobId: string, options: FollowOptions): Promise<Job> {
  const { onEvents, onMode = () => {}, signal } = options;
  let retryMs = options.retryMs ?? RETRY_MS;
  const pollMs = options.pollMs ?? POLL_MS;
  let last = 0;
  let failures = 0;

  /** Delivers the events after `last`; true if one of them ends the job. */
  const take = (events: JobEvent[]): boolean => {
    const fresh = events.filter((e) => e.seq > last).sort((a, b) => a.seq - b.seq);
    if (fresh.length === 0) return false;
    last = fresh[fresh.length - 1]!.seq;
    onEvents(fresh);
    return fresh.some((e) => TERMINAL_EVENTS.has(e.type));
  };

  for (;;) {
    if (failures < STREAM_FAILURES_BEFORE_POLLING) {
      try {
        const headers: Record<string, string> = last > 0 ? { "Last-Event-ID": String(last) } : {};
        const response = await apiStream(`/jobs/${jobId}/events`, { headers, signal });
        if (!response.body) throw new Error("no stream body");
        for await (const message of readSse(response.body, (ms) => (retryMs = ms))) {
          if (take([JSON.parse(message.data) as JobEvent])) break;
        }
      } catch (error) {
        if (fatal(error, signal)) throw error;
        failures += 1;
        if (failures === STREAM_FAILURES_BEFORE_POLLING) onMode("polling");
      }
    }
    try {
      const job = await apiFetch<Job>(`/jobs/${jobId}?after=${last}`, { signal });
      take(job.events);
      if (TERMINAL_STATUS.has(job.status)) return job;
    } catch (error) {
      if (fatal(error, signal)) throw error;
      // A failed poll is tried again after the wait.
    }
    await sleep(failures >= STREAM_FAILURES_BEFORE_POLLING ? pollMs : retryMs, signal);
  }
}
