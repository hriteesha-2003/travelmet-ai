// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Job, JobEvent } from "@/lib/api/generated";

import { followJob } from "./follow-job";
import { readSse } from "./sse";
import { canRetry, outcomeOfJob, progressOf } from "./stages";

const JOB = "j1";

function ev(seq: number, type: JobEvent["type"], message: string, node: string | null = null, data = {}): JobEvent {
  return { job_id: JOB, seq, type, message, node, data, at: "2027-01-03T10:00:00Z" };
}

const sse = (e: JobEvent) => `id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`;

function body(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function all(stream: ReadableStream<Uint8Array>, onRetry?: (ms: number) => void) {
  const out = [];
  for await (const m of readSse(stream, onRetry)) out.push(m);
  return out;
}

function job(status: Job["status"], events: JobEvent[] = []): Job {
  return {
    id: JOB,
    trip_id: "t1",
    type: "generate",
    status,
    attempts: 1,
    error: status === "failed" ? { code: "places_unavailable", message: "Place data is unavailable right now." } : null,
    result: status === "succeeded" ? { version_id: "v1" } : null,
    events,
    created_at: "2027-01-03T10:00:00Z",
    started_at: null,
    finished_at: null,
    updated_at: "2027-01-03T10:00:00Z",
  };
}

const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
const stream = (...chunks: string[]) =>
  new Response(body(...chunks), { status: 200, headers: { "Content-Type": "text/event-stream" } });

afterEach(() => vi.unstubAllGlobals());

describe("readSse", () => {
  it("reads events split across chunks, skipping comments", async () => {
    const one = ev(1, "job.queued", "Queued");
    const text = `retry: 3000\n\n: keepalive\n\n${sse(one)}id: 2\ndata: line one\ndata: line two\n\n`;
    const retries: number[] = [];

    const got = await all(body(text.slice(0, 17), text.slice(17, 40), text.slice(40)), (ms) => retries.push(ms));

    expect(got).toEqual([
      { id: "1", event: "job.queued", data: JSON.stringify(one) },
      { id: "2", event: "message", data: "line one\nline two" },
    ]);
    expect(retries).toEqual([3000]);
  });

  it("accepts CRLF and drops an unfinished event at the end", async () => {
    expect(await all(body("data: a\r\n\r\ndata: half"))).toEqual([{ id: null, event: "message", data: "a" }]);
  });
});

describe("followJob (§13.1 step 2, ADR 0012)", () => {
  type Reply = Response | Error;
  function api(replies: Record<string, Reply[]>) {
    const calls: { url: string; lastEventId: string | null }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const path = url.replace("/api/v1", "");
        calls.push({ url: path, lastEventId: new Headers(init?.headers).get("Last-Event-ID") });
        const key = path.startsWith(`/jobs/${JOB}/events`) ? "stream" : "job";
        const queue = replies[key]!;
        const reply = queue.length > 1 ? queue.shift()! : queue[0]!;
        if (reply instanceof Error) throw reply;
        return reply.clone();
      }),
    );
    return calls;
  }
  const follow = (seen: JobEvent[], modes: string[] = []) =>
    followJob(JOB, {
      signal: new AbortController().signal,
      onEvents: (fresh) => seen.push(...fresh),
      onMode: (m) => modes.push(m),
      retryMs: 0,
      pollMs: 0,
    });

  it("streams until a terminal event, then reads the job's outcome", async () => {
    const events = [ev(1, "job.queued", "Queued"), ev(2, "job.started", "Planning started"), ev(3, "job.awaiting_review", "Ready")];
    const calls = api({ stream: [stream(...events.map(sse))], job: [json(job("succeeded"))] });
    const seen: JobEvent[] = [];

    const ended = await follow(seen);

    expect(ended.status).toBe("succeeded");
    expect(seen.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(calls.map((c) => c.url)).toEqual([`/jobs/${JOB}/events`, `/jobs/${JOB}?after=3`]);
  });

  it("reconnects from the last seq after a dropped stream, with no duplicates", async () => {
    const calls = api({
      stream: [
        stream(sse(ev(1, "job.queued", "Queued")), sse(ev(2, "job.started", "Planning started"))),
        stream(sse(ev(2, "job.started", "Planning started")), sse(ev(3, "job.failed", "Failed"))),
      ],
      job: [json(job("running")), json(job("failed"))],
    });
    const seen: JobEvent[] = [];

    const ended = await follow(seen);

    expect(ended.status).toBe("failed");
    expect(seen.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(calls).toEqual([
      { url: `/jobs/${JOB}/events`, lastEventId: null },
      { url: `/jobs/${JOB}?after=2`, lastEventId: null },
      { url: `/jobs/${JOB}/events`, lastEventId: "2" },
      { url: `/jobs/${JOB}?after=3`, lastEventId: null },
    ]);
  });

  it("falls back to polling when the stream keeps failing", async () => {
    const calls = api({
      stream: [new TypeError("network down")],
      job: [
        json(job("running", [ev(1, "job.queued", "Queued")])),
        json(job("running", [ev(2, "node.started", "Reading your trip", "load_context")])),
        json(job("failed", [ev(3, "job.failed", "Failed")])),
      ],
    });
    const seen: JobEvent[] = [];
    const modes: string[] = [];

    await follow(seen, modes);

    expect(seen.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(modes).toEqual(["polling"]);
    expect(calls.map((c) => c.url)).toEqual([
      `/jobs/${JOB}/events`,
      `/jobs/${JOB}?after=0`,
      `/jobs/${JOB}/events`,
      `/jobs/${JOB}?after=1`,
      `/jobs/${JOB}?after=2`, // polling only from here
    ]);
  });

  it("stops at once for a job that isn't the user's", async () => {
    api({ stream: [json({ error: { code: "job_not_found", message: "Job not found." } }, 404)], job: [json(job("running"))] });
    await expect(follow([])).rejects.toMatchObject({ status: 404, code: "job_not_found" });
  });
});

describe("progressOf: the screen from events only (T-126)", () => {
  it("shows a stage only once its node.started arrives", () => {
    expect(progressOf([ev(1, "job.queued", "Queued")]).stages).toEqual([]);
    // A completion for a node that never reported starting adds nothing.
    expect(progressOf([ev(2, "node.completed", "Found 64 candidate places", "research_places")]).stages).toEqual([]);

    const p = progressOf([
      ev(1, "job.started", "Planning started"),
      ev(2, "node.started", "Reading your trip", "load_context"),
      ev(3, "node.completed", "Planning 3 days in Jaipur", "load_context"),
      ev(4, "node.started", "Finding places that match your interests", "research_places"),
    ]);
    expect(p.status).toBe("Planning started");
    expect(p.stages).toEqual([
      { node: "load_context", label: "Reading your trip", state: "done", detail: "Planning 3 days in Jaipur" },
      { node: "research_places", label: "Finding places that match your interests", state: "running", detail: null },
    ]);
    expect(p.announcement).toBe("Planning 3 days in Jaipur");
    expect(p.outcome).toBeNull();
  });

  it("runs parallel stages side by side and updates a revised stage in place", () => {
    const p = progressOf([
      ev(1, "node.started", "Estimating costs from our price index", "estimate_costs"),
      ev(2, "node.started", "Checking available weather", "fetch_weather"),
      ev(3, "node.completed", "Forecast for 3 days", "fetch_weather"),
      ev(4, "node.started", "Drafting your itinerary", "planner"),
      ev(5, "node.retrying", "The draft didn't come out right; trying again", "planner"),
      ev(6, "node.started", "Drafting your itinerary", "planner"),
      ev(7, "node.completed", "Draft ready (attempt 2)", "planner"),
    ]);
    expect(p.stages.map((s) => [s.node, s.state, s.detail])).toEqual([
      ["estimate_costs", "running", null],
      ["fetch_weather", "done", "Forecast for 3 days"],
      ["planner", "done", "Draft ready (attempt 2)"],
    ]);
  });

  it("reports a failed stage with its reason, and the job's outcome", () => {
    const p = progressOf([
      ev(1, "node.started", "Finding places that match your interests", "research_places"),
      ev(2, "node.failed", "Place data is unavailable right now.", "research_places", { code: "places_unavailable" }),
      ev(3, "job.failed", "Place data is unavailable right now.", null, { code: "places_unavailable" }),
    ]);
    expect(p.stages[0]).toMatchObject({ state: "failed", detail: "Place data is unavailable right now." });
    expect(p.outcome).toEqual({ kind: "failed", code: "places_unavailable", message: "Place data is unavailable right now." });
    expect(canRetry("places_unavailable")).toBe(true);
    expect(canRetry("trip_invalid")).toBe(false);
  });

  it("is ready for review with the version id", () => {
    const p = progressOf([ev(9, "job.awaiting_review", "Your plan is ready to review", null, { version_id: "v1" })]);
    expect(p.outcome).toEqual({ kind: "ready", versionId: "v1", message: "Your plan is ready to review" });
  });

  it("falls back to the job document when no terminal event came", () => {
    expect(outcomeOfJob(job("failed"))).toEqual({
      kind: "failed",
      code: "places_unavailable",
      message: "Place data is unavailable right now.",
    });
    expect(outcomeOfJob(job("running"))).toBeNull();
  });
});
