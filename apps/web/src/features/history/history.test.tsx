// T-209 (S12, ITIN-06): every version of the plan with what changed, and restore.
// What changed comes from the API; the page only puts it into words.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { VersionSummary } from "@/lib/api/generated";
import { ASHA, DEMO, apiError, fakeApi, ok, renderApp, session } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const summary = (over: Partial<VersionSummary>): VersionSummary => ({
  id: "v1",
  version: 1,
  status: "approved",
  created_from: "generation",
  created_at: "2027-01-03T10:00:00Z",
  issues: { critical: 0, warning: 1, info: 0 },
  derived_from: null,
  stops: 9,
  typical_minor: 2_400_000,
  currency: "INR",
  changes: null,
  ...over,
});

const V1 = summary({});
const V2 = summary({
  id: "v2",
  version: 2,
  status: "proposed",
  created_from: "edit",
  derived_from: { version_id: "v1", version: 1 },
  stops: 8,
  typical_minor: 2_350_000,
  changes: { compared_with: 1, days_changed: [1, 3], stops_added: 0, stops_removed: 1, typical_delta_minor: -50_000 },
});

const trip = jaipurTrip({ status: "in_review", current_version_id: "v2", approved_version_id: "v1" });

function open(replies = {}, user = ASHA) {
  const calls = fakeApi({
    "POST /auth/refresh": session(user),
    "GET /trips/t1": ok(trip),
    "GET /trips/t1/versions": ok({ items: [V2, V1] }),
    ...replies,
  });
  const router = renderApp("/trips/t1/versions");
  return { calls, router };
}

afterEach(() => {
  cleanup();
  setAccessToken(null);
});

const row = async (n: number) => {
  const list = await screen.findByRole("list", { name: "Versions, newest first" });
  const item = within(list)
    .getAllByRole("listitem")
    .find((li) => li.getAttribute("data-version") === String(n));
  if (!item) throw new Error(`no version ${n}`);
  return item;
};

describe("Version history (S12)", () => {
  it("lists every version, newest first, with where it came from and what changed", async () => {
    open();
    const newest = await row(2);
    expect(newest).toHaveTextContent("Current");
    expect(newest).toHaveTextContent("Edited from version 1");
    expect(newest).toHaveTextContent("Compared with version 1: day 1, day 3 changed.");
    expect(newest).toHaveTextContent("1 stop removed.");
    expect(newest).toHaveTextContent("₹500 cheaper.");
    const first = await row(1);
    expect(first).toHaveTextContent("The first plan for this trip.");
    expect(first).toHaveTextContent("Approved");
  });

  it("restores an earlier version after saying what will happen, then opens its review", async () => {
    const restored = goldenVersion("jaipur_proposed", { id: "v3", version: 3, created_from: "restore" });
    const { calls, router } = open({ "POST /versions/v1/restore": { status: 201, body: restored } });
    const first = await row(1);
    expect(within(await row(2)).queryByRole("button", { name: /Restore/ })).toBeNull(); // the current one

    fireEvent.click(within(first).getByRole("button", { name: "Restore version 1" }));
    expect(first).toHaveTextContent("Bring back version 1 exactly as it was, as a new version to review?");
    expect(calls).not.toContain("POST /versions/v1/restore");
    fireEvent.click(within(first).getByRole("button", { name: "Restore version 1" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1/review"));
    expect(calls).toContain("POST /versions/v1/restore");
  });

  it("can be called off", async () => {
    const { calls } = open();
    const first = await row(1);
    fireEvent.click(within(first).getByRole("button", { name: "Restore version 1" }));
    fireEvent.click(within(first).getByRole("button", { name: "Keep the current plan" }));
    expect(within(first).getByRole("button", { name: "Restore version 1" })).toBeInTheDocument();
    expect(calls).not.toContain("POST /versions/v1/restore");
  });

  it("says why a restore was refused", async () => {
    open({
      "POST /versions/v1/restore": apiError(409, "job_running", "A plan is being made for this trip. Try again when it's ready."),
    });
    const first = await row(1);
    fireEvent.click(within(first).getByRole("button", { name: "Restore version 1" }));
    fireEvent.click(within(first).getByRole("button", { name: "Restore version 1" }));
    expect(await within(first).findByRole("alert")).toHaveTextContent("A plan is being made for this trip.");
  });

  it("offers no restore to the read-only demo", async () => {
    open({}, DEMO);
    const first = await row(1);
    expect(within(first).queryByRole("button", { name: /Restore/ })).toBeNull();
  });

  it("is reached from the trip page", async () => {
    fakeApi({
      "POST /auth/refresh": session(ASHA),
      "GET /trips/t1": ok(trip),
      "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
    });
    renderApp("/trips/t1");
    expect(await screen.findByRole("link", { name: "Version history" })).toHaveAttribute("href", "/trips/t1/versions");
  });
});
