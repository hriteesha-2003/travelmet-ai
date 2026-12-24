import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NO_PREFERENCES } from "@/features/preferences/preferences";
import { setAccessToken } from "@/lib/api/client";
import { apiError, ASHA, DEMO, fakeApi, ok, renderApp, session, type Reply } from "@/test/app";
import { jaipurTrip } from "@/test/fixtures";

const SAVED = { ...NO_PREFERENCES, pace: "relaxed", access_flags: ["step_free"], saved_at: "2026-12-20T09:00:00Z" };
const PAST = jaipurTrip({ id: "t9", group: "past", status: "approved" });

function api(more: Record<string, Reply> = {}) {
  return fakeApi({
    "POST /auth/refresh": session(ASHA),
    "GET /users/me/preferences": ok(SAVED),
    "GET /trips": ok({ items: [PAST], next_cursor: null }),
    "POST /auth/logout": { status: 204 },
    ...more,
  });
}

/** What was sent to `METHOD path`, parsed. */
function sent(method: string, path: string): unknown[] {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([url, init]) => String(url) === `/api/v1${path}` && init?.method === method)
    .map(([, init]) => JSON.parse(String(init?.body)));
}

const section = (name: string) => within(screen.getByRole("region", { name }));

async function openProfile(more: Record<string, Reply> = {}) {
  const calls = api(more);
  const router = renderApp("/profile");
  await screen.findByRole("heading", { level: 1, name: "Your profile" });
  return { calls, router };
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("S11 profile (T-309)", () => {
  it("is linked from the dashboard", async () => {
    api();
    renderApp("/dashboard");
    fireEvent.click(await screen.findByRole("link", { name: "Profile" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Your profile" })).toBeInTheDocument();
  });

  it("shows the account and renames it everywhere (PREF-05)", async () => {
    const renamed = { ...ASHA, name: "Asha Rao" };
    await openProfile({ "PUT /users/me/profile": ok(renamed) });
    const details = section("Personal details");
    expect(details.getByText(ASHA.email)).toBeInTheDocument();

    fireEvent.change(details.getByLabelText("Name"), { target: { value: "  Asha Rao " } });
    fireEvent.click(details.getByRole("button", { name: "Save name" }));
    expect(await screen.findByText("Name saved.")).toBeInTheDocument();
    expect(sent("PUT", "/users/me/profile")).toEqual([{ name: "Asha Rao" }]);

    fireEvent.click(screen.getByRole("link", { name: "Dashboard" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Hello, Asha Rao" })).toBeInTheDocument();
  });

  it("refuses an empty name before sending it", async () => {
    await openProfile();
    const details = section("Personal details");
    fireEvent.change(details.getByLabelText("Name"), { target: { value: " " } });
    fireEvent.click(details.getByRole("button", { name: "Save name" }));
    expect(await details.findByText(/Enter your name/)).toBeInTheDocument();
    expect(sent("PUT", "/users/me/profile")).toEqual([]);
  });

  it("edits every preference, access needs too, and saves them all (PREF-02, PREF-04)", async () => {
    await openProfile({ "PUT /users/me/preferences": ok({ ...SAVED, pace: "packed" }) });
    const prefs = within(await screen.findByRole("region", { name: "Preferences" }));
    expect(prefs.getByText(/^New trips start with these\. Saved /)).toBeInTheDocument();
    expect(prefs.getByRole("radio", { name: /Relaxed/ })).toBeChecked();
    expect(prefs.getByRole("button", { name: "Step-free access" })).toHaveAttribute("aria-pressed", "true");
    const save = prefs.getByRole("button", { name: "Save preferences" });
    expect(save).toBeDisabled(); // nothing changed yet

    fireEvent.click(prefs.getByRole("radio", { name: /Packed/ }));
    fireEvent.click(prefs.getByRole("button", { name: "Limited walking" }));
    fireEvent.click(save);

    expect(await screen.findByText("Preferences saved. New trips start with them.")).toBeInTheDocument();
    expect(sent("PUT", "/users/me/preferences")).toEqual([
      { ...NO_PREFERENCES, pace: "packed", access_flags: ["step_free", "limited_walking"] },
    ]);
  });

  it("lists past trips as travel history (PREF-05)", async () => {
    const { calls } = await openProfile();
    const history = section("Travel history");
    expect(await history.findByText("Jaipur")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("GET /trips?group=past"))).toBe(true);
  });

  it("changes the password with the current one, and says other devices are signed out (AUTH-05)", async () => {
    await openProfile({ "POST /auth/password/change": { status: 204 } });
    const password = section("Password");
    fireEvent.change(password.getByLabelText("Current password"), { target: { value: "an old passphrase" } });
    fireEvent.change(password.getByLabelText("New password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(password.getByRole("button", { name: "Change password" }));

    expect(await screen.findByText("Password changed. Other devices are signed out.")).toBeInTheDocument();
    expect(sent("POST", "/auth/password/change")).toEqual([
      { current_password: "an old passphrase", new_password: "a brand new passphrase" },
    ]);
    expect(password.getByLabelText("Current password")).toHaveValue("");
  });

  it("puts a wrong current password beside its field", async () => {
    await openProfile({
      "POST /auth/password/change": apiError(400, "wrong_password", "Your current password is incorrect."),
    });
    const password = section("Password");
    fireEvent.change(password.getByLabelText("Current password"), { target: { value: "a guess at it" } });
    fireEvent.change(password.getByLabelText("New password"), { target: { value: "a brand new passphrase" } });
    fireEvent.click(password.getByRole("button", { name: "Change password" }));

    expect(await password.findByText("Your current password is incorrect.")).toBeInTheDocument();
    expect(password.getByLabelText("Current password")).toHaveAttribute("aria-invalid", "true");
  });

  it("deletes the account after the password, signs out and goes home (AUTH-07)", async () => {
    const { calls, router } = await openProfile({ "DELETE /users/me": { status: 204 } });
    fireEvent.click(section("Delete account").getByRole("button", { name: "Delete account…" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Delete your account?" }));
    fireEvent.change(dialog.getByLabelText("Password"), { target: { value: "an old passphrase" } });
    fireEvent.click(dialog.getByRole("button", { name: "Delete my account" }));

    expect(await screen.findByText("Your account and everything in it were deleted.")).toBeInTheDocument();
    expect(sent("DELETE", "/users/me")).toEqual([{ password: "an old passphrase" }]);
    expect(calls).toContain("POST /auth/logout");
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("keeps the account on a wrong password, or while a plan is being made", async () => {
    await openProfile({
      "DELETE /users/me": apiError(400, "wrong_password", "Your current password is incorrect."),
    });
    fireEvent.click(section("Delete account").getByRole("button", { name: "Delete account…" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Delete my account" }));
    expect(await dialog.findByText("Enter your password.")).toBeInTheDocument(); // checked before sending
    expect(sent("DELETE", "/users/me")).toEqual([]);

    fireEvent.change(dialog.getByLabelText("Password"), { target: { value: "a wrong one" } });
    fireEvent.click(dialog.getByRole("button", { name: "Delete my account" }));
    expect(await dialog.findByText("Your password is incorrect.")).toBeInTheDocument();

    fireEvent.click(dialog.getByRole("button", { name: "Keep my account" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("heading", { level: 1, name: "Your profile" })).toBeInTheDocument();
  });

  it("says why it can't delete while a plan is being made", async () => {
    const message = "A plan is being made for one of your trips. Delete your account when it has finished.";
    await openProfile({ "DELETE /users/me": apiError(409, "job_running", message) });
    fireEvent.click(section("Delete account").getByRole("button", { name: "Delete account…" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("Password"), { target: { value: "an old passphrase" } });
    fireEvent.click(dialog.getByRole("button", { name: "Delete my account" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent(message);
  });

  it("is not for the demo, which has no profile link either", async () => {
    fakeApi({ "POST /auth/refresh": session(DEMO), "GET /trips": ok({ items: [], next_cursor: null }) });
    renderApp("/profile");
    expect(await screen.findByRole("heading", { name: "The demo has no profile to change" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Back to the demo trips" }));
    await screen.findByRole("heading", { level: 1, name: /Hello/ });
    expect(screen.queryByRole("link", { name: "Profile" })).not.toBeInTheDocument();
  });
});
