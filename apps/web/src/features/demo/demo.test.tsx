// Demo mode in the browser (DISC-04, UC-05, T-131): one click in, the seeded trips,
// and no control the read-only account can't use. The API refuses the demo's writes
// itself (apps/api tests); these tests check the page says so instead of failing.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Providers } from "@/app/providers";
import { routes } from "@/app/routes";
import { setAccessToken } from "@/lib/api/client";
import type { Trip, UserPublic } from "@/lib/api/generated";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const DEMO: UserPublic = {
  id: "d1",
  name: "Demo traveller",
  email: "demo@travelmet.invalid",
  created_at: "2026-12-20T00:00:00Z",
  role: "demo",
};
const ASHA: UserPublic = { ...DEMO, id: "u1", name: "Asha", email: "asha@example.com", role: "user" };

type Reply = { status: number; body?: unknown };
const ok = (body: unknown): Reply => ({ status: 200, body });
const session = (user: UserPublic) => ok({ access_token: "a1", token_type: "bearer", expires_in: 900, user });
const error = (status: number, code: string, message: string): Reply => ({
  status,
  body: { error: { code, message, details: {}, request_id: "r1" } },
});
const SIGNED_OUT = error(401, "auth_required", "Please sign in again.");

const draft = jaipurTrip({ id: "t2", status: "draft", current_version_id: null, approved_version_id: null });
const tripPage = (items: Trip[]) => ok({ items, next_cursor: null });

/** Answers by "METHOD /path"; a list request matches on its path before the "?". */
function fakeApi(replies: Record<string, Reply>) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const path = url.replace("/api/v1", "");
      const key = `${init.method ?? "GET"} ${path}`;
      calls.push(key);
      const reply =
        key === "GET /health"
          ? ok({ status: "ok", database: "ok" })
          : (replies[key] ?? replies[key.split("?")[0]!] ?? error(404, "not_found", "Not found."));
      return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("Try the demo", () => {
  it("opens the demo's trips from the login page in one click", async () => {
    const calls = fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/demo": session(DEMO),
      "GET /trips": tripPage([jaipurTrip(), draft]),
    });
    const router = renderAt("/login");

    fireEvent.click(await screen.findByRole("button", { name: "Try the demo" }));

    expect(await screen.findByRole("heading", { name: "Hello, Demo traveller" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/dashboard");
    expect(calls.filter((c) => c === "POST /auth/demo")).toHaveLength(1);
    expect(calls).not.toContain("POST /auth/login");

    const banner = screen.getByRole("complementary", { name: "Demo" });
    expect(within(banner).getByText(/read-only demo/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Explore the demo trips" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Demo trips" })).toBeInTheDocument();
    expect(await screen.findAllByText("Jaipur")).not.toHaveLength(0);
    // Nothing that writes: no new trip, no planning a draft.
    expect(screen.queryByRole("link", { name: "Plan a trip" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Plan the trip to/ })).not.toBeInTheDocument();
  });

  it("is on the home page for visitors", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderAt("/");
    expect(await screen.findByRole("button", { name: "Try the demo" })).toBeInTheDocument();
  });

  it("says so when the demo isn't loaded on this server", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/demo": error(503, "demo_unavailable", "The demo isn't available right now."),
    });
    const router = renderAt("/login");

    fireEvent.click(await screen.findByRole("button", { name: "Try the demo" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The demo isn't available right now.");
    expect(router.state.location.pathname).toBe("/login");
  });
});

describe("the demo is read-only", () => {
  it("explains on /trips/new instead of showing the form", async () => {
    fakeApi({ "POST /auth/refresh": session(DEMO) });
    renderAt("/trips/new");

    expect(await screen.findByRole("heading", { name: "The demo can't plan new trips" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Plan a trip" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the demo trips" })).toHaveAttribute("href", "/dashboard");
  });

  it("leads to sign-up, and the new account replaces the demo session", async () => {
    const calls = fakeApi({
      "POST /auth/refresh": session(DEMO),
      "GET /trips": tripPage([]),
      "POST /auth/register": { status: 201, body: ASHA },
      "POST /auth/login": session(ASHA),
    });
    const router = renderAt("/trips/new");

    fireEvent.click(await screen.findByRole("link", { name: "Create an account" }));
    expect(await screen.findByRole("heading", { name: "Create your account" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/register");

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Asha" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long enough passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Demo" })).not.toBeInTheDocument();
    expect(calls).toContain("POST /auth/login");
  });

  it("can still log in to an ordinary account from the demo", async () => {
    fakeApi({ "POST /auth/refresh": session(DEMO) });
    renderAt("/login");
    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
  });

  it("shows a plan in review without Approve or Reject", async () => {
    const inReview = jaipurTrip({ status: "in_review", group: "in_review", approved_version_id: null });
    fakeApi({
      "POST /auth/refresh": session(DEMO),
      "GET /trips/t1": ok(inReview),
      "GET /versions/v1": ok(goldenVersion("jaipur_needs_review")),
    });
    renderAt("/trips/t1/review");

    expect(
      await screen.findByText("The demo is read-only: you can look at this plan, but not approve or reject it."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    // The issues are still there to read.
    expect(screen.getAllByText(/over the budget/).length).toBeGreaterThan(0);
  });

  it("has no planning button on a draft trip's page", async () => {
    fakeApi({ "POST /auth/refresh": session(DEMO), "GET /trips/t2": ok(draft) });
    renderAt("/trips/t2");

    expect(await screen.findByRole("heading", { name: "No plan yet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Plan the trip to/ })).not.toBeInTheDocument();
  });
});

describe("an ordinary account", () => {
  it("keeps every control, and sees no demo banner", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), "GET /trips": tripPage([draft]) });
    renderAt("/dashboard");

    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Plan a trip" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Plan the trip to Jaipur" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Demo" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Your trips" })).toBeInTheDocument());
  });
});
