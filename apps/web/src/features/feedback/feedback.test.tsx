// T-306 (PERS-01): thumbs up or down on a stop, the plan and an assistant reply, with an
// optional reason, stored with its target.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { Conversation, Feedback, Rate } from "@/lib/api/generated";
import { ASHA, DEMO, renderApp, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const AT = "2027-01-03T10:00:00Z";
const STOP = { type: "activity", id: "act_01", version_id: "v1" } as const;

const saved = (body: Rate, over: Partial<Feedback> = {}): Feedback => ({
  id: "f1",
  target: body.target,
  trip_id: "t1",
  rating: body.rating,
  reason: body.reason ?? null,
  place: null,
  created_at: AT,
  updated_at: AT,
  ...over,
});

type Route = (init: RequestInit) => Reply;

/** Like fakeApi, but a route can answer from the request: POST /feedback echoes the rating. */
function api(routes: Record<string, Route>, user = ASHA): { calls: string[]; posted: Rate[] } {
  const calls: string[] = [];
  const posted: Rate[] = [];
  const all: Record<string, Route> = {
    "POST /auth/refresh": () => ({
      status: 200,
      body: { access_token: "a1", token_type: "bearer", expires_in: 900, user },
    }),
    "GET /health": () => ({ status: 200, body: { status: "ok", database: "ok" } }),
    "GET /trips/t1": () => ({ status: 200, body: jaipurTrip() }),
    "GET /versions/v1": () => ({ status: 200, body: goldenVersion("jaipur_proposed", { status: "approved" }) }),
    "GET /feedback": () => ({ status: 200, body: { items: [] } }),
    "POST /feedback": (init) => {
      const body = JSON.parse(String(init.body)) as Rate;
      posted.push(body);
      return { status: 200, body: saved(body) };
    },
    ...routes,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const key = `${init.method ?? "GET"} ${url.replace("/api/v1", "")}`;
      calls.push(key);
      const route = all[key] ?? all[key.split("?")[0]!];
      const reply = route
        ? route(init)
        : { status: 404, body: { error: { code: "not_found", message: "Not found.", details: {}, request_id: "r1" } } };
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return { calls, posted };
}

/** A stop's thumbs, once the ratings already given have loaded (they're disabled until then). */
async function stopRating(name = "Amber Fort") {
  const group = await screen.findByRole("group", { name: `Rate ${name}` });
  await waitFor(() => expect(within(group).getAllByRole("button")[0]).toBeEnabled());
  return group;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("FeedbackThumbs (T-306, PERS-01)", () => {
  it("rates a stop, stored with its target, then offers its reasons", async () => {
    const { posted, calls } = api({});
    renderApp("/trips/t1");
    const group = await stopRating();
    const up = within(group).getByRole("button", { name: "Thumbs up for Amber Fort" });
    expect(up).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(up);

    await waitFor(() => expect(up).toHaveAttribute("aria-pressed", "true"));
    expect(posted).toEqual([{ target: STOP, rating: "up", reason: null }]);
    expect(calls).toContain("GET /feedback?trip_id=t1");
    const why = screen.getByRole("group", { name: "Why? (optional)" });
    expect(
      within(why)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Fits my interests", "Good value"]);
    expect(within(group).getByRole("status")).toHaveTextContent("Saved");
  });

  it("sends a reason with the rating, and takes it back on a second tap", async () => {
    const { posted } = api({});
    renderApp("/trips/t1");
    fireEvent.click(within(await stopRating()).getByRole("button", { name: "Thumbs down for Amber Fort" }));
    const far = await screen.findByRole("button", { name: "Too far" });

    fireEvent.click(far);
    await waitFor(() => expect(far).toHaveAttribute("aria-pressed", "true"));
    fireEvent.click(far);
    await waitFor(() => expect(far).toHaveAttribute("aria-pressed", "false"));

    expect(posted).toEqual([
      { target: STOP, rating: "down", reason: null },
      { target: STOP, rating: "down", reason: "too_far" },
      { target: STOP, rating: "down", reason: null },
    ]);
  });

  it("shows the ratings already given, and a pressed thumb sends nothing again", async () => {
    const before = saved({ target: STOP, rating: "down", reason: "too_far" });
    const { posted } = api({ "GET /feedback": () => ({ status: 200, body: { items: [before] } }) });
    renderApp("/trips/t1");
    const group = await stopRating();
    const down = within(group).getByRole("button", { name: "Thumbs down for Amber Fort" });
    await waitFor(() => expect(down).toHaveAttribute("aria-pressed", "true"));
    expect(screen.getByRole("button", { name: "Too far" })).toHaveAttribute("aria-pressed", "true");
    // Another stop with the same id in another version isn't this one.
    expect(within(await stopRating("Johari Bazaar")).getAllByRole("button")[0]).toHaveAttribute(
      "aria-pressed",
      "false",
    );

    fireEvent.click(down);
    expect(posted).toEqual([]);
  });

  it("rates the whole plan", async () => {
    const { posted } = api({});
    renderApp("/trips/t1");
    const plan = await screen.findByRole("region", { name: "How is this plan?" });
    const down = within(plan).getByRole("button", { name: "Thumbs down for this plan" });
    await waitFor(() => expect(down).toBeEnabled());
    fireEvent.click(down);
    fireEvent.click(await within(plan).findByRole("button", { name: "Too rushed" }));
    await waitFor(() => expect(posted).toHaveLength(2));
    expect(posted[1]).toEqual({ target: { type: "itinerary", id: "v1" }, rating: "down", reason: "too_rushed" });
  });

  it("rates an assistant reply, but not a failed one", async () => {
    const chat: Conversation = {
      trip_id: "t1",
      updated_at: AT,
      messages: [
        { id: "m1", role: "user", text: "Is it open on Monday?", created_at: AT, job_id: "j1" },
        { id: "m2", role: "assistant", text: "Yes, from 9:30.", created_at: AT, job_id: "j1" },
        { id: "m3", role: "user", text: "And on Tuesday?", created_at: AT, job_id: "j2" },
        { id: "m4", role: "assistant", text: "The assistant couldn't answer.", created_at: AT, failed: true },
      ],
    };
    const { posted } = api({ "GET /trips/t1/assistant/messages": () => ({ status: 200, body: chat }) });
    renderApp("/trips/t1");
    fireEvent.click(await screen.findByRole("button", { name: "Ask the assistant" }));
    const panel = await screen.findByRole("dialog", { name: "Trip assistant" });
    const thumbs = await within(panel).findAllByRole("group", { name: "Rate this answer" });
    expect(thumbs).toHaveLength(1);

    const up = within(thumbs[0]!).getByRole("button", { name: "Thumbs up for this answer" });
    await waitFor(() => expect(up).toBeEnabled());
    fireEvent.click(up);
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toEqual({
      target: { type: "assistant_reply", id: "m2", trip_id: "t1" },
      rating: "up",
      reason: null,
    });
  });

  it("says why a rating wasn't saved", async () => {
    api({
      "POST /feedback": () => ({
        status: 404,
        body: {
          error: {
            code: "version_not_found",
            message: "This version could not be found.",
            details: {},
            request_id: "r1",
          },
        },
      }),
    });
    renderApp("/trips/t1");
    const group = await stopRating();
    fireEvent.click(within(group).getByRole("button", { name: "Thumbs up for Amber Fort" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This version could not be found.");
    expect(within(group).getByRole("button", { name: "Thumbs up for Amber Fort" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("offers the demo no thumbs, and asks for no ratings", async () => {
    const { calls } = api({}, DEMO);
    renderApp("/trips/t1");
    await screen.findByText("City Palace");
    expect(screen.queryByRole("group", { name: /^Rate / })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "How is this plan?" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("GET /feedback"))).toBe(false);
  });
});
