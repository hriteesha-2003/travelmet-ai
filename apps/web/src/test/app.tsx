// The whole app in a memory router, against a tiny fake API (T-131, T-132).
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";

import { Providers } from "@/app/providers";
import { routes } from "@/app/routes";
import type { JobEvent, UserPublic } from "@/lib/api/generated";

/**
 * A JSON reply; with `stream` a server-sent event stream (text/event-stream); with
 * `file` a download, as the .ics export sends it (T-408).
 */
export type Reply = { status: number; body?: unknown; stream?: string; file?: { text: string; type: string; name: string } };

export const ok = (body: unknown): Reply => ({ status: 200, body });

export const apiError = (status: number, code: string, message: string): Reply => ({
  status,
  body: { error: { code, message, details: {}, request_id: "r1" } },
});

/** A job's events as one finished stream, as `GET /jobs/{id}/events` sends them. */
export const events = (list: JobEvent[]): Reply => ({
  status: 200,
  stream: list.map((e) => `id: ${e.seq}\nevent: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join(""),
});

export const download = (text: string, type: string, name: string): Reply => ({
  status: 200,
  file: { text, type, name },
});

export const SIGNED_OUT = apiError(401, "auth_required", "Please sign in again.");

export const ASHA: UserPublic = {
  id: "u1",
  name: "Asha",
  email: "asha@example.com",
  created_at: "2026-12-20T00:00:00Z",
  role: "user",
};

export const DEMO: UserPublic = {
  id: "d1",
  name: "Demo traveller",
  email: "demo@travelmet.invalid",
  created_at: "2026-12-20T00:00:00Z",
  role: "demo",
};

export const session = (user: UserPublic): Reply =>
  ok({ access_token: "a1", token_type: "bearer", expires_in: 900, user });

/**
 * Answers by "METHOD /path"; a request with a query also matches its path before
 * the "?". Unknown routes answer 404. Returns every request, in order.
 */
export function fakeApi(replies: Record<string, Reply>): string[] {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const key = `${init.method ?? "GET"} ${url.replace("/api/v1", "")}`;
      calls.push(key);
      const reply =
        key === "GET /health"
          ? ok({ status: "ok", database: "ok" })
          : (replies[key] ?? replies[key.split("?")[0]!] ?? apiError(404, "not_found", "Not found."));
      if (reply.file !== undefined) {
        const { text, type, name } = reply.file;
        return new Response(text, {
          status: reply.status,
          headers: { "Content-Type": type, "Content-Disposition": `attachment; filename="${name}"` },
        });
      }
      if (reply.stream !== undefined) {
        return new Response(reply.stream, { status: reply.status, headers: { "Content-Type": "text/event-stream" } });
      }
      return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

export function renderApp(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}
