// S1 Landing, minimal (DISC-01, T-132). The check: "Search hands off to S5". What
// the search holds arrives in Create Trip, for a signed-in user and through the
// sign-in detour alike. The URL format itself is in features/trips/handoff.test.ts.
import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import { ASHA, SIGNED_OUT, fakeApi, ok, renderApp, session } from "@/test/app";

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

const NO_PLACES = ok({ items: [] });

function search({ where, travellers, budget }: { where?: string; travellers?: number; budget?: string }) {
  const form = screen.getByRole("search", { name: "Plan a trip" });
  if (where !== undefined) fireEvent.change(within(form).getByLabelText("Where to?"), { target: { value: where } });
  if (travellers !== undefined) {
    fireEvent.change(within(form).getByLabelText("Travellers"), { target: { value: String(travellers) } });
  }
  if (budget !== undefined) fireEvent.change(within(form).getByLabelText("Budget"), { target: { value: budget } });
  fireEvent.click(within(form).getByRole("button", { name: "Plan my trip" }));
}

describe("the landing page", () => {
  it("has the headline, the search, how it works, the demo and the footer", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Your next journey, intelligently planned." }),
    ).toBeInTheDocument();
    const form = screen.getByRole("search", { name: "Plan a trip" });
    for (const label of ["Where to?", "When", "Travellers", "Budget"]) {
      expect(within(form).getByLabelText(label)).toBeInTheDocument();
    }
    const steps = within(screen.getByRole("region", { name: "How it works" })).getAllByRole("listitem");
    expect(steps).toHaveLength(3);
    expect(steps[0]).toHaveTextContent("Step 1: Tell us about the trip");
    expect(await screen.findByRole("button", { name: "Try the demo" })).toBeInTheDocument();

    const footer = screen.getByRole("navigation", { name: "Site" });
    for (const [name, href] of [
      ["About", "/about"],
      ["Privacy", "/privacy"],
      ["Terms", "/terms"],
    ]) {
      expect(within(footer).getByRole("link", { name })).toHaveAttribute("href", href);
    }
  });

  it("offers a signed-in user their trips, not the demo", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA) });
    renderApp("/");

    expect(await screen.findByRole("link", { name: "Your trips" })).toHaveAttribute("href", "/dashboard");
    expect(screen.queryByRole("button", { name: "Try the demo" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Log in" })).not.toBeInTheDocument();
  });
});

describe("the search hands off to Create Trip (S5)", () => {
  it("fills in S5 with what was entered", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), "GET /destinations/search": NO_PLACES });
    const router = renderApp("/");
    await screen.findByRole("link", { name: "Your trips" });

    search({ where: "Jaipur", travellers: 3, budget: "40000" });

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/trips/new");
    expect(screen.getByLabelText("Destination")).toHaveValue("Jaipur");
    expect(screen.getByLabelText("Travellers")).toHaveValue(3);
    expect(screen.getByLabelText("Budget for the whole trip")).toHaveValue("40000");
    expect(screen.getByRole("combobox", { name: "Currency" })).toHaveTextContent("INR");
  });

  it("keeps the search through signing in", async () => {
    fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "POST /auth/login": session(ASHA),
      "GET /destinations/search": NO_PLACES,
    });
    const router = renderApp("/");
    await screen.findByRole("button", { name: "Try the demo" });

    search({ where: "Kolkata", travellers: 4 });

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    const next = new URLSearchParams(router.state.location.search).get("next") ?? "";
    expect(next).toBe("/trips/new?destination=Kolkata&travellers=4");
    // A new visitor's way, sign-up, keeps it too.
    expect(screen.getByRole("link", { name: "Create an account" })).toHaveAttribute(
      "href",
      `/register?next=${encodeURIComponent(next)}`,
    );

    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "asha@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long enough passphrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(screen.getByLabelText("Destination")).toHaveValue("Kolkata");
    expect(screen.getByLabelText("Travellers")).toHaveValue(4);
  });

  it("fills in S5's dates from the search", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), "GET /destinations/search": NO_PLACES });
    renderApp("/trips/new?start=2027-03-10&days=3&travellers=2");

    expect(await screen.findByRole("heading", { level: 1, name: "Plan a trip" })).toBeInTheDocument();
    expect(screen.getByText("10 Mar – 12 Mar 2027")).toBeInTheDocument();
  });

  it("stops on a budget S5 couldn't read, and stays on the page", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA) });
    const router = renderApp("/");
    await screen.findByRole("link", { name: "Your trips" });

    search({ budget: "lots" });

    expect(await screen.findByText("Enter a number, like 25000.")).toBeInTheDocument();
    expect(screen.getByLabelText("Budget")).toHaveAttribute("aria-invalid", "true");
    expect(router.state.location.pathname).toBe("/");
  });
});

describe("the footer pages", () => {
  it.each([
    ["/about", "About Travelmet AI", /© OpenStreetMap contributors/],
    ["/privacy", "Privacy", /You can delete your account, with all its trips and plans, from your profile/],
    ["/terms", "Terms", /Travelmet doesn't book anything/],
  ])("%s says what it covers", async (path, title, text) => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp(path);

    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Site" })).toBeInTheDocument();
  });

  it("shows the system status on About", async () => {
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/about");
    expect(await screen.findByRole("heading", { name: "System status" })).toBeInTheDocument();
  });
});
