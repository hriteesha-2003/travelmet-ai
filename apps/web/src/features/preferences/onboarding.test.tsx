import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import { apiError, ASHA, DEMO, fakeApi, ok, renderApp, session } from "@/test/app";

import { NO_PREFERENCES } from "./preferences";

const signedIn = { "POST /auth/refresh": session(ASHA), "GET /destinations/supported": ok([]) };
const SAVED_AT = "2026-12-24T09:00:00Z";

/** The bodies sent to PUT /users/me/preferences. */
function savedBodies(): unknown[] {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([url, init]) => String(url).endsWith("/users/me/preferences") && init?.method === "PUT")
    .map(([, init]) => JSON.parse(String(init?.body)));
}

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const next = () => fireEvent.click(screen.getByRole("button", { name: "Next" }));

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("S3 onboarding (T-106, PREF-01)", () => {
  it("asks one question at a time, reviews the answers, then saves exactly those", async () => {
    const answers = {
      ...NO_PREFERENCES,
      styles: ["cultural"],
      interests: ["history", "food"],
      budget_band: "moderate",
      transport: "public_transit",
      pace: "relaxed",
    };
    fakeApi({ ...signedIn, "PUT /users/me/preferences": ok({ ...answers, saved_at: SAVED_AT }) });
    const router = renderApp("/onboarding?next=%2Ftrips%2Fnew");

    await heading("What kind of trips do you enjoy?");
    expect(screen.getByText("Question 1 of 6")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Cultural" }));
    expect(screen.getByRole("button", { name: "Cultural" })).toHaveAttribute("aria-pressed", "true");
    next();

    // A new question moves focus to its heading, for a screen reader.
    expect(await heading("What do you like to see and do?")).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "History" }));
    fireEvent.click(screen.getByRole("button", { name: "Food" }));
    next();

    await heading("How much room do you like in your budget?");
    fireEvent.click(screen.getByRole("radio", { name: /Moderate/ }));
    next();

    await heading("Where do you like to stay?");
    fireEvent.click(screen.getByRole("radio", { name: /Premium/ }));
    fireEvent.click(screen.getByRole("button", { name: "Skip this question" })); // and clears it

    await heading("How do you like to get around?");
    fireEvent.click(screen.getByRole("radio", { name: /Public transit/ }));
    next();

    await heading("How full should your days be?");
    fireEvent.click(screen.getByRole("radio", { name: /Relaxed/ }));
    next();

    await heading("Your preferences");
    const review = within(document.querySelector("dl") as HTMLElement);
    expect(review.getByText("Cultural")).toBeInTheDocument();
    expect(review.getByText("History, Food")).toBeInTheDocument();
    expect(review.getByText("Moderate")).toBeInTheDocument();
    expect(review.getByText("No preference")).toBeInTheDocument(); // the skipped stay
    expect(savedBodies()).toEqual([]); // nothing is saved before the review is confirmed

    fireEvent.click(screen.getByRole("button", { name: "Save preferences" }));
    await heading("Plan a trip");
    expect(savedBodies()).toEqual([answers]);
    expect(router.state.location.pathname).toBe("/trips/new");
  });

  it("changes one answer from the review", async () => {
    fakeApi(signedIn);
    renderApp("/onboarding");
    await heading("What kind of trips do you enjoy?");
    for (let i = 0; i < 6; i++) next();
    await heading("Your preferences");
    expect(screen.getByText("Review")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Change pace" }));
    await heading("How full should your days be?");
    fireEvent.click(screen.getByRole("radio", { name: /Packed/ }));
    next();
    await heading("Your preferences");
    expect(screen.getByText("Packed")).toBeInTheDocument();
  });

  it("keeps an answer when going back", async () => {
    fakeApi(signedIn);
    renderApp("/onboarding");
    await heading("What kind of trips do you enjoy?");
    fireEvent.click(screen.getByRole("button", { name: "Foodie" }));
    next();
    await heading("What do you like to see and do?");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await heading("What kind of trips do you enjoy?");
    expect(screen.getByRole("button", { name: "Foodie" })).toHaveAttribute("aria-pressed", "true");
  });

  it("allows five interests at most", async () => {
    fakeApi(signedIn);
    renderApp("/onboarding");
    await heading("What kind of trips do you enjoy?");
    next();
    await heading("What do you like to see and do?");
    for (const name of ["History", "Culture", "Art", "Food", "Nature"]) {
      fireEvent.click(screen.getByRole("button", { name }));
    }
    expect(screen.getByRole("button", { name: "Shopping" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Nature" })).toBeEnabled(); // a picked one can still be removed
  });

  it("'Skip for now' saves nothing, and a new trip keeps the form's defaults", async () => {
    const calls = fakeApi(signedIn);
    const router = renderApp("/onboarding?next=%2Ftrips%2Fnew");
    await heading("What kind of trips do you enjoy?");
    fireEvent.click(screen.getByRole("link", { name: "Skip for now" }));

    await heading("Plan a trip");
    expect(router.state.location.pathname).toBe("/trips/new");
    expect(calls.filter((c) => c.startsWith("PUT"))).toEqual([]);
    expect(screen.getByRole("radio", { name: /Balanced/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /Mid-range/ })).toBeChecked();
    expect(screen.queryByText(/Started from your saved preferences/)).not.toBeInTheDocument();
  });

  it("says so when saving fails, and keeps the answers", async () => {
    fakeApi({ ...signedIn, "PUT /users/me/preferences": apiError(503, "database_unavailable", "Busy.") });
    const router = renderApp("/onboarding");
    await heading("What kind of trips do you enjoy?");
    fireEvent.click(screen.getByRole("button", { name: "Family" }));
    for (let i = 0; i < 6; i++) next();
    await heading("Your preferences");
    fireEvent.click(screen.getByRole("button", { name: "Save preferences" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Your preferences couldn't be saved.");
    expect(router.state.location.pathname).toBe("/onboarding");
    expect(screen.getByText("Family")).toBeInTheDocument();
  });

  it("is not for the demo account, which can't save preferences", async () => {
    const calls = fakeApi({ "POST /auth/refresh": session(DEMO) });
    renderApp("/onboarding");
    await heading("The demo has no preferences to set");
    await waitFor(() => expect(calls).toContain("POST /auth/refresh"));
    expect(screen.queryByRole("button", { name: "Save preferences" })).not.toBeInTheDocument();
  });
});
