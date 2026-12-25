// T-303 (ASST-02, PLAT-09): the answer renders as it is written; 429 over the limit.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Conversation, JobEvent, Message } from "@/lib/api/generated";

import { answerFrom, useAssistant } from "./useAssistant";

const TRIP = "t1";
const AT = "2027-01-03T10:00:00Z";

const question = (over: Partial<Message> = {}): Message => ({
  id: "m1",
  role: "user",
  text: "Is the City Palace open on Monday?",
  created_at: AT,
  job_id: "j1",
  tools: [],
  notices: [],
  failed: false,
  ...over,
});

const reply = (over: Partial<Message> = {}): Message => ({
  id: "m2",
  role: "assistant",
  text: "Yes: the City Palace opens at 9:30.",
  created_at: AT,
  job_id: "j1",
  tools: [{ name: "weather", status: "unavailable" }],
  notices: ["The weather is unavailable right now: the weather service didn't answer."],
  failed: false,
  ...over,
});

const ev = (seq: number, type: JobEvent["type"], message: string, data: Record<string, unknown> = {}): JobEvent => ({
  job_id: "j1",
  seq,
  type,
  node: type === "assistant.delta" ? "assistant" : null,
  message,
  data,
  at: AT,
});
const frame = (e: JobEvent) => `id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`;

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const apiError = (status: number, code: string, message: string, details = {}, headers = {}) =>
  new Response(JSON.stringify({ error: { code, message, details, request_id: "r1" } }), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

/** An event stream the test writes to, one event at a time. */
function liveStream() {
  const encoder = new TextEncoder();
  let push: (e: JobEvent) => void = () => {};
  let close: () => void = () => {};
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      push = (e) => controller.enqueue(encoder.encode(frame(e)));
      close = () => controller.close();
    },
  });
  return {
    response: new Response(body, {
      headers: { "Content-Type": "text/event-stream" },
    }),
    push,
    close,
  };
}

type Route = (init: RequestInit) => Response | Promise<Response>;

function api(routes: Record<string, Route>): string[] {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const key = `${init.method ?? "GET"} ${url.replace("/api/v1", "")}`;
      calls.push(key);
      const route = routes[key] ?? routes[key.split("?")[0]!];
      return route ? route(init) : apiError(404, "not_found", "Not found.");
    }),
  );
  return calls;
}

/** `GET /jobs/{id}`: read once after the stream ends, for the job's final state. */
const ended =
  (id: string, status: "succeeded" | "failed", error: { code: string; message: string } | null = null) =>
  () =>
    json({
      id,
      trip_id: TRIP,
      type: "assistant",
      status,
      attempts: 1,
      error,
      result: status === "succeeded" ? { version_id: null, message_id: "m2" } : null,
      events: [],
      created_at: AT,
      started_at: AT,
      finished_at: AT,
      updated_at: AT,
      cancel_requested: false,
    });

const chat = (...messages: Message[]): Conversation => ({
  trip_id: TRIP,
  messages,
  updated_at: messages.length ? AT : null,
});

function Probe() {
  const { messages, answering, error, send, busy } = useAssistant(TRIP);
  return (
    <div>
      <ul>
        {messages.map((m) => (
          <li key={m.id} data-testid={`said-${m.role}`}>
            {m.text}
            {(m.notices ?? []).map((n) => (
              <em key={n}>{n}</em>
            ))}
          </li>
        ))}
      </ul>
      {answering && (
        <p data-testid="answering">
          <span>{answering.status}</span>
          <output>{answering.text}</output>
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <button type="button" disabled={busy} onClick={() => send("Is the City Palace open on Monday?")}>
        Send
      </button>
    </div>
  );
}

function renderProbe() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <Probe />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("useAssistant (T-303)", () => {
  it("renders the answer piece by piece as the events arrive", async () => {
    const stream = liveStream();
    api({
      "GET /trips/t1/assistant/messages": () => json(chat()),
      "POST /trips/t1/assistant/messages": () => json({ job_id: "j1", message: question() }, 202),
      "GET /jobs/j1/events": () => stream.response,
      "GET /jobs/j1": ended("j1", "succeeded"),
    });
    renderProbe();
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));

    expect(await screen.findByTestId("said-user")).toHaveTextContent("Is the City Palace open on Monday?");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // one question at a time

    await act(async () => stream.push(ev(1, "job.started", "Reading your question")));
    expect(await screen.findByText("Reading your question")).toBeInTheDocument();

    const output = () => screen.getByTestId("answering").querySelector("output")!;
    await act(async () =>
      stream.push(
        ev(2, "assistant.delta", "Writing the answer", {
          text: "Yes: the City ",
        }),
      ),
    );
    await waitFor(() => expect(output()).toHaveTextContent("Yes: the City"));
    expect(output()).not.toHaveTextContent("9:30");

    await act(async () =>
      stream.push(
        ev(3, "assistant.delta", "Writing the answer", {
          text: "Palace opens at 9:30.",
        }),
      ),
    );
    await waitFor(() => expect(output()).toHaveTextContent("Yes: the City Palace opens at 9:30."));

    await act(async () => {
      stream.push(ev(4, "job.succeeded", "Answered", { message: reply() }));
      stream.close();
    });
    expect(await screen.findByTestId("said-assistant")).toHaveTextContent("Yes: the City Palace opens at 9:30.");
    expect(screen.getByTestId("said-assistant")).toHaveTextContent("The weather is unavailable right now");
    await waitFor(() => expect(screen.queryByTestId("answering")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });

  it("shows the limit's own message on 429 and saves nothing", async () => {
    const calls = api({
      "GET /trips/t1/assistant/messages": () => json(chat()),
      "POST /trips/t1/assistant/messages": () =>
        apiError(
          429,
          "rate_limited",
          "You can ask the assistant again in 12 minutes.",
          { retry_after_s: 720 },
          {
            "Retry-After": "720",
          },
        ),
    });
    renderProbe();
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("You can ask the assistant again in 12 minutes.");
    expect(screen.queryByTestId("said-user")).not.toBeInTheDocument();
    expect(calls.filter((c) => c.startsWith("GET /jobs"))).toEqual([]);
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });

  it("follows an answer still being written when the chat opens", async () => {
    api({
      "GET /trips/t1/assistant/messages": () => json(chat(question({ job_id: "j9" }))),
      "GET /jobs/j9/events": () =>
        new Response(
          [
            ev(5, "assistant.delta", "Writing the answer", { text: "Yes." }),
            ev(6, "job.succeeded", "Answered", {
              message: reply({ job_id: "j9", text: "Yes." }),
            }),
          ]
            .map((e) => frame({ ...e, job_id: "j9" }))
            .join(""),
          { headers: { "Content-Type": "text/event-stream" } },
        ),
      "GET /jobs/j9": ended("j9", "succeeded"),
    });
    renderProbe();
    expect(await screen.findByTestId("said-assistant")).toHaveTextContent("Yes.");
  });

  it("follows the answer already on its way when the trip is busy with one", async () => {
    api({
      "GET /trips/t1/assistant/messages": () => json(chat()),
      "POST /trips/t1/assistant/messages": () =>
        apiError(409, "job_active", "The assistant is still answering.", {
          job_id: "j1",
          type: "assistant",
        }),
      "GET /jobs/j1/events": () =>
        new Response(frame(ev(1, "job.succeeded", "Answered", { message: reply() })), {
          headers: { "Content-Type": "text/event-stream" },
        }),
      "GET /jobs/j1": ended("j1", "succeeded"),
    });
    renderProbe();
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByTestId("said-assistant")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("while a plan is being made, says so instead of following it", async () => {
    const calls = api({
      "GET /trips/t1/assistant/messages": () => json(chat()),
      "POST /trips/t1/assistant/messages": () =>
        apiError(409, "job_active", "This trip is already being planned.", {
          job_id: "jp",
          type: "generate",
        }),
    });
    renderProbe();
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This trip is already being planned.");
    expect(calls).not.toContain("GET /jobs/jp/events");
  });

  it("a failed answer is the chat's own failed reply, not a second error", async () => {
    let failed = false;
    api({
      "GET /trips/t1/assistant/messages": () =>
        json(
          failed
            ? chat(
                question(),
                reply({
                  failed: true,
                  text: "The assistant couldn't answer.",
                  notices: [],
                }),
              )
            : chat(),
        ),
      "POST /trips/t1/assistant/messages": () => json({ job_id: "j1", message: question() }, 202),
      "GET /jobs/j1/events": () => {
        failed = true;
        return new Response(
          frame(
            ev(1, "job.failed", "The assistant couldn't answer.", {
              code: "llm_unavailable",
            }),
          ),
          {
            headers: { "Content-Type": "text/event-stream" },
          },
        );
      },
      "GET /jobs/j1": () =>
        json({
          id: "j1",
          trip_id: TRIP,
          type: "assistant",
          status: "failed",
          attempts: 1,
          error: {
            code: "llm_unavailable",
            message: "The assistant couldn't answer.",
          },
          result: null,
          events: [],
          created_at: AT,
          started_at: AT,
          finished_at: AT,
          updated_at: AT,
          cancel_requested: false,
        }),
    });
    renderProbe();
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByTestId("said-assistant")).toHaveTextContent("The assistant couldn't answer.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("answerFrom", () => {
  it("adds each piece in order and keeps the latest status", () => {
    const start = { jobId: "j1", text: "", status: null };
    const after = answerFrom(start, [
      ev(1, "node.progress", "Looking at the weather"),
      ev(2, "assistant.delta", "Writing the answer", { text: "Dry " }),
      ev(3, "assistant.delta", "Writing the answer", { text: "and sunny." }),
    ]);
    expect(after).toEqual({
      jobId: "j1",
      text: "Dry and sunny.",
      status: "Looking at the weather",
    });
  });
});
