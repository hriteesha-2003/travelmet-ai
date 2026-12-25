// T-305 (ASST-01, S10): the assistant works as a slide-over and as a mobile sheet.
import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { Conversation, Job, JobEvent, Message, Proposal } from "@/lib/api/generated";
import { ASHA, DEMO, apiError, events, fakeApi, ok, renderApp, session, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

import { SIDE } from "./suggestions";

const AT = "2027-01-03T10:00:00Z";
const TRIP = jaipurTrip({ status: "in_review", approved_version_id: null });
const VERSION = goldenVersion("jaipur_proposed");

const question = (over: Partial<Message> = {}): Message => ({
  id: "m1",
  role: "user",
  text: "Can we skip the Amber Fort?",
  created_at: AT,
  job_id: "j1",
  tools: [],
  notices: [],
  failed: false,
  ...over,
});

const PROPOSAL: Proposal = {
  id: "p1",
  version_id: "v1",
  revision: 0,
  changes: [
    {
      activity_id: "act_01",
      action: "remove",
      day: null,
      position: null,
      start: null,
      summary: "Remove Amber Fort from day 1",
    },
  ],
  typical_before: "INR 36,850",
  typical_after: "INR 35,650",
  status: "proposed",
  applied_version_id: null,
};

const reply = (over: Partial<Message> = {}): Message => ({
  id: "m2",
  role: "assistant",
  text: "Yes: removing the Amber Fort frees your first morning.",
  created_at: AT,
  job_id: "j1",
  tools: [{ name: "weather", status: "unavailable" }],
  notices: ["The weather is unavailable right now: the weather service didn't answer."],
  failed: false,
  proposal: PROPOSAL,
  ...over,
});

const chat = (...messages: Message[]): Reply =>
  ok({ trip_id: "t1", messages, updated_at: messages.length ? AT : null } satisfies Conversation);

const ev = (seq: number, type: JobEvent["type"], message: string, data: Record<string, unknown> = {}): JobEvent => ({
  job_id: "j1",
  seq,
  type,
  node: type === "assistant.delta" ? "assistant" : null,
  message,
  data,
  at: AT,
});

const finished: Job = {
  id: "j1",
  trip_id: "t1",
  type: "assistant",
  status: "succeeded",
  attempts: 1,
  error: null,
  result: { version_id: null, message_id: "m2" },
  events: [],
  created_at: AT,
  started_at: AT,
  finished_at: AT,
  updated_at: AT,
};

/** matchMedia as a device of this width answers SIDE (min-width: 768px). */
function screenWidth(side: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: query === SIDE ? side : false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList,
  );
}

function tripPage(replies: Record<string, Reply>, user = ASHA) {
  const calls = fakeApi({
    "POST /auth/refresh": session(user),
    "GET /trips/t1": ok(TRIP),
    "GET /versions/v1": ok(VERSION),
    ...replies,
  });
  renderApp("/trips/t1");
  return calls;
}

async function openAssistant() {
  fireEvent.click(await screen.findByRole("button", { name: "Ask the assistant" }));
  return screen.findByRole("dialog", { name: "Trip assistant" });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("AssistantPanel", () => {
  it("opens as a slide-over from the right from tablet up", async () => {
    screenWidth(true);
    tripPage({ "GET /trips/t1/assistant/messages": chat() });
    const panel = await openAssistant();
    expect(panel).toHaveAttribute("data-vaul-drawer-direction", "right");
    // The trip it answers about, and the plan it reads.
    expect(within(panel).getByText("Jaipur")).toBeInTheDocument();
    expect(await within(panel).findByText("plan v1, in review")).toBeInTheDocument();
  });

  it("opens as a sheet from the bottom on a phone", async () => {
    screenWidth(false);
    tripPage({ "GET /trips/t1/assistant/messages": chat() });
    const panel = await openAssistant();
    expect(panel).toHaveAttribute("data-vaul-drawer-direction", "bottom");
    expect(within(panel).getByRole("textbox", { name: "Your question" })).toBeInTheDocument();
  });

  it("says when there's no plan yet, and suggests questions about the destination", async () => {
    screenWidth(true);
    tripPage({
      "GET /trips/t1": ok(jaipurTrip({ status: "draft", current_version_id: null, approved_version_id: null })),
      "GET /trips/t1/assistant/messages": chat(),
    });
    const panel = await openAssistant();
    expect(within(panel).getByText("no plan yet")).toBeInTheDocument();
    const suggested = await within(panel).findByRole("list", { name: "Suggested questions" });
    expect(within(suggested).getByRole("button", { name: "What's worth seeing in Jaipur?" })).toBeInTheDocument();
  });

  it("asks, then shows the answer as it is written, with what was unavailable", async () => {
    screenWidth(false);
    const written = reply({ proposal: null });
    const calls = tripPage({
      "GET /trips/t1/assistant/messages": chat(),
      "POST /trips/t1/assistant/messages": { status: 202, body: { job_id: "j1", message: question() } },
      "GET /jobs/j1/events": events([
        ev(1, "job.started", "Reading your question"),
        ev(2, "assistant.delta", "", { text: "Yes: removing the Amber Fort " }),
        ev(3, "assistant.delta", "", { text: "frees your first morning." }),
        ev(4, "job.succeeded", "Answered", { message: written }),
      ]),
      "GET /jobs/j1": ok(finished),
    });
    const panel = await openAssistant();
    const box = within(panel).getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: "Can we skip the Amber Fort?" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Send" }));

    const log = within(panel).getByRole("list", { name: "Conversation" });
    expect(await within(log).findByText("Can we skip the Amber Fort?")).toBeInTheDocument();
    expect(await within(log).findByText(written.text)).toBeInTheDocument();
    expect(within(log).getByText("AI-written")).toBeInTheDocument();
    const unavailable = within(log).getByRole("list", { name: "Unavailable" });
    expect(unavailable).toHaveTextContent("The weather is unavailable right now");
    expect(calls).toContain("POST /trips/t1/assistant/messages");
    expect(box).toHaveValue("");
  });

  it("offers suggested questions for an empty chat, asked with one tap", async () => {
    screenWidth(true);
    const calls = tripPage({
      "GET /trips/t1/assistant/messages": chat(),
      "POST /trips/t1/assistant/messages": apiError(503, "assistant_off", "The assistant is off right now."),
    });
    const panel = await openAssistant();
    const suggested = await within(panel).findByRole("list", { name: "Suggested questions" });
    // From the plan: day 1 starts at the Amber Fort.
    fireEvent.click(within(suggested).getByRole("button", { name: "Where can we eat near Amber Fort?" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent("The assistant is off right now.");
    const post = vi
      .mocked(fetch)
      .mock.calls.find(([url, init]) => String(url).endsWith("/assistant/messages") && init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ text: "Where can we eat near Amber Fort?" });
    expect(calls).toContain("POST /trips/t1/assistant/messages");
  });

  it("sends with Enter, and Shift+Enter starts a new line instead", async () => {
    screenWidth(true);
    const calls = tripPage({
      "GET /trips/t1/assistant/messages": chat(),
      "POST /trips/t1/assistant/messages": apiError(
        429,
        "rate_limited",
        "You can ask the assistant again in 30 minutes.",
      ),
    });
    const panel = await openAssistant();
    const box = within(panel).getByRole("textbox", { name: "Your question" });
    fireEvent.change(box, { target: { value: "Is it open on Monday?" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(calls).not.toContain("POST /trips/t1/assistant/messages");
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await within(panel).findByRole("alert")).toHaveTextContent("You can ask the assistant again in 30 minutes.");
    expect(calls).toContain("POST /trips/t1/assistant/messages");
  });

  it("applies a suggested change as a new version, and links to its review", async () => {
    screenWidth(true);
    const made = goldenVersion("jaipur_proposed", { id: "v2", version: 2 });
    const calls = tripPage({
      "GET /trips/t1/assistant/messages": chat(question(), reply()),
      "POST /trips/t1/assistant/proposals/p1/apply": ok(made),
    });
    const panel = await openAssistant();
    const change = await within(panel).findByRole("region", { name: "Suggested change" });
    expect(change).toHaveTextContent("Remove Amber Fort from day 1");
    expect(change).toHaveTextContent("INR 36,850");
    expect(change).toHaveTextContent("INR 35,650");
    expect(change).toHaveTextContent("Nothing changes until you press Apply.");
    expect(calls).not.toContain("POST /trips/t1/assistant/proposals/p1/apply");

    fireEvent.click(within(change).getByRole("button", { name: "Apply" }));
    expect(await within(change).findByText("Change applied")).toBeInTheDocument();
    expect(within(change).getByRole("link", { name: "Review it" })).toHaveAttribute("href", "/trips/t1/review");
    expect(within(change).queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
    expect(calls.filter((c) => c === "POST /trips/t1/assistant/proposals/p1/apply")).toHaveLength(1);
  });

  it("says why a change can't be applied any more", async () => {
    screenWidth(true);
    tripPage({
      "GET /trips/t1/assistant/messages": chat(question(), reply()),
      "POST /trips/t1/assistant/proposals/p1/apply": apiError(
        409,
        "proposal_stale",
        "The plan has changed since this was suggested. Ask again for a new suggestion.",
      ),
    });
    const panel = await openAssistant();
    const change = await within(panel).findByRole("region", { name: "Suggested change" });
    fireEvent.click(within(change).getByRole("button", { name: "Apply" }));
    expect(await within(change).findByRole("alert")).toHaveTextContent(
      "The plan has changed since this was suggested.",
    );
    expect(within(change).getByRole("button", { name: "Apply" })).toBeEnabled();
  });

  it("shows an applied change as applied when the chat is read again", async () => {
    screenWidth(false);
    tripPage({
      "GET /trips/t1/assistant/messages": chat(
        question(),
        reply({ proposal: { ...PROPOSAL, status: "applied", applied_version_id: "v2" } }),
      ),
    });
    const panel = await openAssistant();
    const change = await within(panel).findByRole("region", { name: "Suggested change" });
    expect(within(change).getByText("Change applied")).toBeInTheDocument();
    expect(within(change).queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
  });

  it("shows what the model and place names say as plain text, never as markup or links", async () => {
    // T-310 (§16.5): an injected reply or OSM name can't load an image, run a script or link out.
    const injected = "<img src=x onerror=alert(1)> ![map](https://evil.example/leak.png) [go](https://evil.example)";
    const named = "Remove <script>alert(1)</script> from day 1";
    screenWidth(true);
    tripPage({
      "GET /trips/t1/assistant/messages": chat(
        question(),
        reply({
          text: injected,
          notices: [],
          proposal: { ...PROPOSAL, changes: PROPOSAL.changes.map((change) => ({ ...change, summary: named })) },
        }),
      ),
    });
    const panel = await openAssistant();
    expect(await within(panel).findByText(injected)).toBeInTheDocument();
    expect(within(panel).getByText(named)).toBeInTheDocument();
    expect(panel.querySelector("img, script, iframe, a[href*='evil']")).toBeNull();
  });

  it("lets the demo read the chat, but not ask or apply", async () => {
    screenWidth(true);
    tripPage({ "GET /trips/t1/assistant/messages": chat(question(), reply()) }, DEMO);
    const panel = await openAssistant();
    await within(panel).findByRole("region", { name: "Suggested change" });
    expect(
      within(panel).getByText("The demo can't ask the assistant. Create an account to try it."),
    ).toBeInTheDocument();
    expect(within(panel).queryByRole("textbox")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
    expect(within(panel).getByText("The demo can't change plans.")).toBeInTheDocument();
  });
});
