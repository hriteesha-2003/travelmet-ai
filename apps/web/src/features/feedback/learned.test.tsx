// T-308 (PERS-03): "What we've learned" shows the signals new plans use, and clears them.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { SignalsRead } from "@/lib/api/generated";
import { ASHA, DEMO, renderApp, type Reply } from "@/test/app";

import { kindName, placeList } from "./kinds";

const LEARNED: SignalsRead = {
  learned: [
    { kind: "palace", direction: "less", up: [], down: ["Hawa Mahal", "City Palace"] },
    {
      kind: "museum",
      direction: "more",
      up: ["Albert Hall Museum", "Anokhi Museum", "Jaipur Wax Museum", "Gem Museum"],
      down: [],
    },
  ],
  forming: [
    { kind: "fort", direction: null, up: ["Amber Fort"], down: [] },
    { kind: "marketplace", direction: null, up: ["Johari Bazaar"], down: ["Bapu Bazaar"] },
  ],
  min_places: 2,
};
const NOTHING: SignalsRead = { learned: [], forming: [], min_places: 2 };

type Route = () => Reply;

function api(routes: Record<string, Route>, user = ASHA): string[] {
  const calls: string[] = [];
  const all: Record<string, Route> = {
    "POST /auth/refresh": () => ({
      status: 200,
      body: { access_token: "a1", token_type: "bearer", expires_in: 900, user },
    }),
    "GET /health": () => ({ status: 200, body: { status: "ok", database: "ok" } }),
    ...routes,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const key = `${init.method ?? "GET"} ${url.replace("/api/v1", "")}`;
      calls.push(key);
      const reply = all[key]?.() ?? {
        status: 404,
        body: { error: { code: "not_found", message: "Not found.", details: {}, request_id: "r1" } },
      };
      return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("What we've learned (T-308, PERS-03)", () => {
  it("shows what new plans use, the places behind it, and what isn't learned yet", async () => {
    api({ "GET /users/me/signals": () => ({ status: 200, body: LEARNED }) });
    renderApp("/learned");
    const used = await screen.findByRole("region", { name: "Used in new plans" });
    expect(used).toHaveTextContent("Fewer palaces");
    expect(used).toHaveTextContent("You didn't like Hawa Mahal and City Palace.");
    expect(used).toHaveTextContent("More museums");
    expect(used).toHaveTextContent("You liked Albert Hall Museum, Anokhi Museum, Jaipur Wax Museum, and 1 more.");
    const forming = screen.getByRole("region", { name: "Not learned yet" });
    expect(forming).toHaveTextContent("You liked Amber Fort. Rate 1 more fort the same way and new plans will use it.");
    expect(forming).toHaveTextContent("Your ratings disagree: you liked Johari Bazaar but not Bapu Bazaar.");
  });

  it("clears it after asking, and then shows nothing learned", async () => {
    let state = LEARNED;
    const calls = api({
      "GET /users/me/signals": () => ({ status: 200, body: state }),
      "DELETE /users/me/signals": () => {
        state = NOTHING;
        return { status: 204 };
      },
    });
    renderApp("/learned");
    fireEvent.click(await screen.findByRole("button", { name: "Clear what we've learned" }));
    const dialog = await screen.findByRole("dialog", { name: "Clear what we've learned?" });
    expect(dialog).toHaveTextContent("Plans already made don't change");
    expect(calls).not.toContain("DELETE /users/me/signals");

    fireEvent.click(within(dialog).getByRole("button", { name: "Clear" }));

    expect(await screen.findByRole("region", { name: "Nothing yet" })).toBeInTheDocument();
    expect(calls.filter((c) => c === "DELETE /users/me/signals")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Clear what we've learned" })).not.toBeInTheDocument();
  });

  it("keeps everything when the traveller changes their mind", async () => {
    const calls = api({ "GET /users/me/signals": () => ({ status: 200, body: LEARNED }) });
    renderApp("/learned");
    fireEvent.click(await screen.findByRole("button", { name: "Clear what we've learned" }));
    fireEvent.click(await screen.findByRole("button", { name: "Keep it" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(calls).not.toContain("DELETE /users/me/signals");
    expect(screen.getByRole("region", { name: "Used in new plans" })).toBeInTheDocument();
  });

  it("says why a clear failed", async () => {
    api({
      "GET /users/me/signals": () => ({ status: 200, body: LEARNED }),
      "DELETE /users/me/signals": () => ({
        status: 503,
        body: {
          error: {
            code: "service_unavailable",
            message: "Please try again in a moment.",
            details: {},
            request_id: "r1",
          },
        },
      }),
    });
    renderApp("/learned");
    fireEvent.click(await screen.findByRole("button", { name: "Clear what we've learned" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Clear" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Please try again in a moment.");
  });

  it("with no ratings yet, says how to start", async () => {
    api({ "GET /users/me/signals": () => ({ status: 200, body: NOTHING }) });
    renderApp("/learned");
    const empty = await screen.findByRole("region", { name: "Nothing yet" });
    expect(empty).toHaveTextContent("Rate stops in your plans with a thumbs up or down.");
    expect(screen.queryByRole("button", { name: "Clear what we've learned" })).not.toBeInTheDocument();
  });

  it("lets the demo look, but not clear", async () => {
    api({ "GET /users/me/signals": () => ({ status: 200, body: LEARNED }) }, DEMO);
    renderApp("/learned");
    await screen.findByRole("region", { name: "Used in new plans" });
    expect(screen.queryByRole("button", { name: "Clear what we've learned" })).not.toBeInTheDocument();
    expect(screen.getByText("The demo can't change what it has learned.")).toBeInTheDocument();
  });

  it("names kinds of place in the singular and plural", () => {
    expect([kindName("place_of_worship", 2), kindName("cafe", 1), kindName("tea_house", 2)]).toEqual([
      "places of worship",
      "café",
      "tea houses",
    ]);
    expect(placeList(["A"])).toBe("A");
    expect(placeList(["A", "B", "C", "D", "E"])).toBe("A, B, C, and 2 more");
  });
});
