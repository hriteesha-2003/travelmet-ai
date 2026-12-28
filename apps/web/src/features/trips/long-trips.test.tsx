// T-215 (TRIP-10, D-24): the trip form allows what the server allows, 7 days unless
// long trips are on, and keeps 7 when it can't ask.
import { cleanup, screen } from "@testing-library/react";
import { addDays } from "date-fns";
import { afterEach, describe, expect, it } from "vitest";

import { NO_PREFERENCES } from "@/features/preferences/preferences";
import { setAccessToken } from "@/lib/api/client";
import { ASHA, fakeApi, ok, renderApp, session } from "@/test/app";

import { prefillFrom } from "./handoff";
import { validateTrip } from "./rules";

const LIMITS_ON = { min_days: 1, max_days: 14, min_travellers: 1, max_travellers: 10 };

function open(limits?: typeof LIMITS_ON) {
  fakeApi({
    "POST /auth/refresh": session(ASHA),
    "GET /users/me/preferences": ok({ ...NO_PREFERENCES, saved_at: null }),
    ...(limits ? { "GET /trips/limits": ok(limits) } : {}),
  });
  renderApp("/trips/new");
}

/**
 * The form, once signed in and the limits are asked for. Under the whole suite's load the
 * page can take longer than findBy's 1 s default (it failed that way twice), so wait longer.
 */
const SLOW = { timeout: 5000 };
const formShown = () => screen.findByRole("heading", { level: 1, name: "Plan a trip" }, SLOW);

afterEach(() => {
  cleanup();
  setAccessToken(null);
});

describe("Trip length (TRIP-10)", () => {
  it("says 1 to 14 days when the server has long trips on", async () => {
    open(LIMITS_ON);
    await formShown();
    expect(await screen.findByText(/^1 to 14 days\./, {}, SLOW)).toBeInTheDocument();
  });

  it("keeps 1 to 7 days when the server can't be asked", async () => {
    open();
    await formShown();
    expect(screen.getByText(/^1 to 7 days\./)).toBeInTheDocument();
  });

  it("checks the days against the server's limit", () => {
    const now = new Date();
    const start = addDays(now, 30).toISOString().slice(0, 10);
    const body = { start_date: start, days: 10 };
    expect(validateTrip(body, now).days).toBe("Trips can be 1 to 7 days.");
    expect(validateTrip(body, now, 14).days).toBeUndefined();
    expect(validateTrip({ ...body, days: 15 }, now, 14).days).toBe("Trips can be 1 to 14 days.");
  });

  it("a search for a long trip reaches the form, which checks it", () => {
    const start = addDays(new Date(), 30).toISOString().slice(0, 10);
    const form = prefillFrom(new URLSearchParams({ start, days: "10" })).form;
    expect(form.dates?.to).toEqual(addDays(form.dates!.from!, 9));
    expect(prefillFrom(new URLSearchParams({ start, days: "15" })).form.dates).toBeUndefined();
  });
});
