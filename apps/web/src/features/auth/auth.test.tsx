import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Providers } from "@/app/providers";
import { routes } from "@/app/routes";
import { apiFetch, setAccessToken } from "@/lib/api/client";

import { safeNext } from "./next";
import { refreshSession } from "./session";

// --- a tiny fake API ------------------------------------------------------------------

type Reply = { status: number; body?: unknown };
type Handler = (init: RequestInit) => Reply;

const USER = {
  id: "u1",
  name: "Asha",
  email: "asha@example.com",
  created_at: "2026-12-01T00:00:00Z",
  role: "user",
};
const session = (token = "access-1", expires_in = 900) => ({
  status: 200,
  body: { access_token: token, token_type: "bearer", expires_in, user: USER },
});
const error = (status: number, code: string, message = "x", details = {}) => ({
  status,
  body: { error: { code, message, details, request_id: "r1" } },
});
const SIGNED_OUT = error(401, "auth_required", "Please sign in again.");

function fakeApi(handlers: Record<string, Handler | Reply | Reply[]>) {
  const calls: { key: string; init: RequestInit }[] = [];
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${url.replace("/api/v1", "")}`;
    calls.push({ key, init });
    const handler = handlers[key];
    let reply: Reply;
    if (typeof handler === "function") reply = handler(init);
    else if (Array.isArray(handler)) reply = handler.length > 1 ? handler.shift()! : handler[0]!;
    else reply = handler ?? { status: 404, body: { status: "ok", database: "ok" } };
    if (key === "GET /health") reply = { status: 200, body: { status: "ok", database: "ok" } };
    return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
      status: reply.status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, count: (key: string) => calls.filter((c) => c.key === key).length };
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

/** Sets an input's value the way typing would (user-event is not a dependency here). */
function fill(input: HTMLElement, value: string) {
  fireEvent.change(input, { target: { value } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  setAccessToken(null);
});

// --- protected routes ---------------------------------------------------------------

describe("protected routes", () => {
  it("sends a logged-out visitor to /login and remembers where they were going", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });

    const router = renderAt("/dashboard");

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toBe("?next=%2Fdashboard");
  });

  it("restores the session from the refresh cookie on reload, with no login screen", async () => {
    const api = fakeApi({ "POST /auth/refresh": session() });

    renderAt("/dashboard");

    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    const refresh = api.calls.find((c) => c.key === "POST /auth/refresh")!;
    expect(new Headers(refresh.init.headers).get("X-Travelmet-CSRF")).toBe("1");
    expect(refresh.init.credentials).toBe("include");
  });

  it("sends a signed-in user away from /login", async () => {
    fakeApi({ "POST /auth/refresh": session() });

    const router = renderAt("/login");

    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/dashboard");
  });
});

// --- login -------------------------------------------------------------------------------

describe("login", () => {
  it("signs in and continues to the page from ?next=", async () => {
    const api = fakeApi({ "POST /auth/refresh": SIGNED_OUT, "POST /auth/login": session() });
    const router = renderAt("/login?next=%2Fdashboard");

    fill(await screen.findByLabelText("Email"), "Asha@Example.com ");
    fill(screen.getByLabelText("Password"), "correct horse battery");
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/dashboard");
    const login = api.calls.find((c) => c.key === "POST /auth/login")!;
    expect(JSON.parse(login.init.body as string)).toEqual({
      email: "Asha@Example.com",
      password: "correct horse battery",
    });
  });

  it("shows one message for wrong credentials and does not try to refresh", async () => {
    const api = fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/login": error(401, "invalid_credentials", "Email or password is incorrect."),
    });
    renderAt("/login");

    fill(await screen.findByLabelText("Email"), "asha@example.com");
    fill(screen.getByLabelText("Password"), "wrong password");
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(api.count("POST /auth/refresh")).toBe(1); // only the page-load check
  });

  it("validates inline before calling the API", async () => {
    const api = fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderAt("/login");

    fill(await screen.findByLabelText("Email"), "not-an-email");
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(
      "Enter an email address like name@example.com.",
    );
    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription("Enter your password.");
    expect(api.count("POST /auth/login")).toBe(0);
  });

  it("says so when a session ended by itself", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });

    renderAt("/login?expired=1");

    expect(await screen.findByText(/Your session ended\./)).toHaveAttribute("role", "status");
  });
});

// --- register ----------------------------------------------------------------------------

describe("register", () => {
  async function fillAndSubmit(password = "correct horse battery") {
    fill(await screen.findByLabelText("Name"), " Asha ");
    fill(screen.getByLabelText("Email"), "asha@example.com");
    fill(screen.getByLabelText("Password"), password);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
  }

  it("creates the account, signs in, offers onboarding, then lands on the dashboard", async () => {
    const api = fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/register": { status: 201, body: USER },
      "POST /auth/login": session(),
    });
    renderAt("/register");

    await fillAndSubmit();

    // S3 (T-106): a few questions first, which can be skipped.
    expect(await screen.findByRole("heading", { name: "What kind of trips do you enjoy?" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Skip for now" }));
    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    const sent = JSON.parse(api.calls.find((c) => c.key === "POST /auth/register")!.init.body as string);
    expect(sent).toEqual({ name: "Asha", email: "asha@example.com", password: "correct horse battery" });
  });

  it("puts 'email taken' next to the email field", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/register": error(409, "email_taken", "An account with this email already exists."),
    });
    renderAt("/register");

    await fillAndSubmit();

    await waitFor(() =>
      expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(
        "An account with this email already exists. Try logging in.",
      ),
    );
  });

  it("shows the API's field messages inline (e.g. a common password)", async () => {
    const message = "This password is too common. Choose a less guessable one.";
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/register": error(422, "validation_error", "Some fields are invalid.", {
        fields: [{ loc: ["body", "password"], msg: message, type: "value_error" }],
      }),
    });
    renderAt("/register");

    await fillAndSubmit("password123");

    await waitFor(() =>
      expect(screen.getByLabelText("Password")).toHaveAccessibleDescription(message),
    );
  });

  it("checks password length before sending", async () => {
    const api = fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderAt("/register");

    await fillAndSubmit("short");

    expect(screen.getByLabelText("Password")).toHaveAccessibleDescription(
      "Use at least 8 characters.",
    );
    expect(api.count("POST /auth/register")).toBe(0);
  });
});

// --- logout and silent refresh ---------------------------------------------------------

describe("session lifetime", () => {
  it("logs out: revokes on the server, then shows the login page", async () => {
    const api = fakeApi({ "POST /auth/refresh": session(), "POST /auth/logout": { status: 204 } });
    const router = renderAt("/dashboard");

    fireEvent.click(await screen.findByRole("button", { name: "Log out" }));

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    const logout = api.calls.find((c) => c.key === "POST /auth/logout")!;
    expect(new Headers(logout.init.headers).get("X-Travelmet-CSRF")).toBe("1");
  });

  it("refreshes shortly before the access token expires, without the user noticing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = fakeApi({ "POST /auth/refresh": [session("access-1"), session("access-2")] });
    renderAt("/dashboard");
    expect(await screen.findByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
    expect(api.count("POST /auth/refresh")).toBe(1);

    await act(() => vi.advanceTimersByTimeAsync((900 - 60) * 1000));

    expect(api.count("POST /auth/refresh")).toBe(2);
    expect(screen.getByRole("heading", { name: "Hello, Asha" })).toBeInTheDocument();
  });

  it("on a 401 mid-session refreshes once and retries the request", async () => {
    const api = fakeApi({
      "POST /auth/refresh": [session("access-1"), session("access-2")],
      "GET /trips": [SIGNED_OUT, { status: 200, body: [] }],
    });
    renderAt("/dashboard");
    await screen.findByRole("heading", { name: "Hello, Asha" });

    await expect(apiFetch("/trips")).resolves.toEqual([]);

    const retry = api.calls.filter((c) => c.key === "GET /trips")[1]!;
    expect(new Headers(retry.init.headers).get("Authorization")).toBe("Bearer access-2");
  });

  it("when the session has ended, a 401 sends the user to login with a notice", async () => {
    fakeApi({
      "POST /auth/refresh": [session("access-1"), SIGNED_OUT],
      "GET /trips": SIGNED_OUT,
    });
    const router = renderAt("/dashboard");
    await screen.findByRole("heading", { name: "Hello, Asha" });

    await act(() => apiFetch("/trips").catch(() => null));

    expect(await screen.findByText(/Your session ended\./)).toHaveAttribute("role", "status");
    expect(router.state.location.search).toContain("expired=1");
  });

  it("never runs two refreshes at once (reuse detection would end the session)", async () => {
    const api = fakeApi({ "POST /auth/refresh": session() });

    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);

    expect(a).toEqual(b);
    expect(api.count("POST /auth/refresh")).toBe(1);
  });
});

// --- ?next= safety -----------------------------------------------------------------------

describe("safeNext", () => {
  it.each([
    ["/dashboard", "/dashboard"],
    ["/trips/1?tab=map", "/trips/1?tab=map"],
    ["https://evil.example", null],
    ["//evil.example", null],
    ["/\\evil.example", null],
    ["/login", null],
    ["", null],
    [null, null],
  ])("%s → %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});
