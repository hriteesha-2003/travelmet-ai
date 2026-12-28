import type { Job, JobEvent } from "@/lib/api/generated";

export type StageState = "running" | "retrying" | "done" | "failed";

/** One row of the planning screen (§S6): a graph node, as its events report it. */
export interface Stage {
  node: string;
  /** The node's own words while it runs, from its `node.started` event. */
  label: string;
  state: StageState;
  /** The latest result, retry or failure message for this node. */
  detail: string | null;
}

export type Outcome =
  | { kind: "ready"; versionId: string | null; message: string }
  | { kind: "failed"; code: string | null; message: string }
  | { kind: "cancelled"; message: string };

export interface Progress {
  stages: Stage[];
  /** The job's latest own message: "Planning started", "…restarted after an interruption". */
  status: string | null;
  outcome: Outcome | null;
  /** The latest completed stage's message, for the polite live region. */
  announcement: string | null;
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);

/**
 * The screen's state from the job's events, and nothing else: a stage appears only
 * when its `node.started` arrives (T-126's check), and every message shown is the
 * one the worker wrote. A node that runs again (a revision, or a resume after a
 * crash) updates its row rather than adding one.
 */
export function progressOf(events: readonly JobEvent[]): Progress {
  const stages: Stage[] = [];
  const rows = new Map<string, Stage>();
  let status: string | null = null;
  let outcome: Outcome | null = null;
  let announcement: string | null = null;

  for (const event of [...events].sort((a, b) => a.seq - b.seq)) {
    const row = event.node ? rows.get(event.node) : undefined;
    switch (event.type) {
      case "node.started":
        if (!event.node) break;
        if (row) Object.assign(row, { label: event.message, state: "running", detail: null });
        else {
          const added: Stage = { node: event.node, label: event.message, state: "running", detail: null };
          rows.set(event.node, added);
          stages.push(added);
        }
        break;
      case "node.progress":
        if (row) row.detail = event.message;
        break;
      case "node.retrying":
        if (row) Object.assign(row, { state: "retrying", detail: event.message });
        break;
      case "node.completed":
        if (row) Object.assign(row, { state: "done", detail: event.message });
        announcement = event.message;
        break;
      case "node.failed":
        if (row) Object.assign(row, { state: "failed", detail: event.message });
        break;
      case "job.started":
        status = event.message;
        break;
      case "job.awaiting_review":
      case "job.succeeded":
        outcome = { kind: "ready", versionId: text(event.data.version_id), message: event.message };
        break;
      case "job.failed":
        outcome = { kind: "failed", code: text(event.data.code), message: event.message };
        break;
      case "job.cancelled":
        outcome = { kind: "cancelled", message: event.message };
        break;
      default:
        break;
    }
  }
  return { stages, status, outcome, announcement };
}

/** §17: failures a new attempt can't fix. Everything else offers "Try again". */
const NOT_RETRYABLE: ReadonlySet<string> = new Set(["trip_invalid", "coverage_insufficient"]);

export const canRetry = (code: string | null) => code === null || !NOT_RETRYABLE.has(code);

/**
 * The outcome from the job document, for a job whose stream ended without a
 * terminal event (ADR 0012: the job, not the events, holds the outcome).
 */
export function outcomeOfJob(job: Job | null): Outcome | null {
  if (!job) return null;
  if (job.status === "succeeded") {
    return { kind: "ready", versionId: job.result?.version_id ?? null, message: "Your plan is ready to review" };
  }
  if (job.status === "failed") {
    return {
      kind: "failed",
      code: job.error?.code ?? null,
      message: job.error?.message ?? "Something went wrong while planning. Try again.",
    };
  }
  if (job.status === "cancelled") return { kind: "cancelled", message: "Planning cancelled" };
  return null;
}
