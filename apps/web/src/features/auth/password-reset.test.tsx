import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import { apiError, fakeApi, renderApp, SIGNED_OUT } from "@/test/app";

const TOKEN = "k2p9Xw4fYt1qL0aZr8sNvB3mC6dE5hJ7uG";

/** What was sent to `POST path`, parsed. */
function sent(path: string): unknown[] {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([url, init]) => String(url) === `/api/v1${path}` && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init?.body)));
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("password reset by link (T-309, AUTH-06)", () => {
  it("is offered on the log-in page, and asks for a link by email", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT, "POST /auth/password/reset-request": { status: 202 } });
    renderApp("/login");
    fireEvent.click(await screen.findByRole("link", { name: "Forgot your password?" }));
    await screen.findByRole("heading", { name: "Reset your password" });

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: " asha@example.com " } });
    fireEvent.click(screen.getByRole("button", { name: "Send the link" }));

    expect(await screen.findByText("Check your email.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("If there's an account for asha@example.com");
    expect(sent("/auth/password/reset-request")).toEqual([{ email: "asha@example.com" }]);
  });

  it("checks the email before sending", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/forgot-password");
    await screen.findByRole("heading", { name: "Reset your password" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha" } });
    fireEvent.click(screen.getByRole("button", { name: "Send the link" }));

    expect(await screen.findByText("Enter an email address like name@example.com.")).toBeInTheDocument();
    expect(sent("/auth/password/reset-request")).toEqual([]);
  });

  it("says plainly when the server can't send links", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/password/reset-request": apiError(503, "reset_unavailable", "Not here."),
    });
    renderApp("/forgot-password");
    await screen.findByRole("heading", { name: "Reset your password" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Send the link" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("isn't available on this server yet");
  });

  it("sets the new password from the link, then asks to log in with it", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT, "POST /auth/password/reset": { status: 204 } });
    const router = renderApp(`/reset-password?token=${TOKEN}`);
    await screen.findByRole("heading", { name: "Choose a new password" });

    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the new password" }));

    expect(await screen.findByText("Your password was changed. Log in with the new one.")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(sent("/auth/password/reset")).toEqual([{ token: TOKEN, new_password: "a brand new passphrase" }]);
  });

  it("checks the new password before sending", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp(`/reset-password?token=${TOKEN}`);
    await screen.findByRole("heading", { name: "Choose a new password" });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "short" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the new password" }));

    expect(await screen.findByText(/at least 8 characters/i, { selector: "p[id$='-error']" })).toBeInTheDocument();
    expect(sent("/auth/password/reset")).toEqual([]);
  });

  it("offers a new link when this one is used or expired", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/password/reset": apiError(400, "reset_invalid", "Invalid."),
    });
    renderApp(`/reset-password?token=${TOKEN}`);
    await screen.findByRole("heading", { name: "Choose a new password" });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the new password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This link is invalid or has expired.");
    fireEvent.click(screen.getByRole("link", { name: "Ask for a new link" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Reset your password" })).toBeInTheDocument());
  });

  it("says at once when a link has no token", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/reset-password");
    expect(await screen.findByRole("alert")).toHaveTextContent("This link is invalid or has expired.");
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
  });
});
