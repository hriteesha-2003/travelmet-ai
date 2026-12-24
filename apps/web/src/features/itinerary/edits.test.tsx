// T-202 in the browser (ITIN-04, BUD-04): change a stop's time, note or pin, or remove
// it. The API answers with the version and its budget worked out again; the page shows
// what it got and adds nothing up itself.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { Trip, VersionRead } from "@/lib/api/generated";
import { money } from "@/lib/format";
import { ASHA, DEMO, apiError, fakeApi, ok, renderApp, session, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const PATCH = "PATCH /versions/v1/activities/act_01";
const reviewing = jaipurTrip({ status: "in_review", approved_version_id: null });

function open(replies: Record<string, Reply>, { trip = reviewing, user = ASHA }: { trip?: Trip; user?: typeof ASHA } = {}) {
  const calls = fakeApi({
    "POST /auth/refresh": session(user),
    "GET /trips/t1": ok(trip),
    "GET /versions/v1": ok(goldenVersion("jaipur_proposed")),
    ...replies,
  });
  const router = renderApp("/trips/t1");
  return { calls, router };
}

const sent = () => {
  const call = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === "PATCH");
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>;
};

async function editAmber() {
  const card = await screen.findByRole("article", { name: "Amber Fort" });
  fireEvent.click(within(card).getByRole("button", { name: "Edit Amber Fort" }));
  return within(screen.getByRole("form", { name: "Edit Amber Fort" }));
}

function edited(change: (v: VersionRead) => void, over: Partial<VersionRead> = {}): VersionRead {
  const version = goldenVersion("jaipur_proposed", { revision: 1, ...over });
  change(version);
  return version;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
});

describe("Editing a stop (T-202)", () => {
  it("removes a stop after a confirmation and shows the budget the API sent back", async () => {
    const after = edited((v) => {
      v.days[0]!.slots.shift();
      v.budget!.typical_minor = 1_234_500;
    });
    const { calls } = open({ [PATCH]: ok(after) });
    const form = await editAmber();

    fireEvent.click(form.getByRole("button", { name: "Remove stop" }));
    expect(calls).not.toContain(PATCH); // asks first
    fireEvent.click(form.getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(screen.queryByRole("article", { name: "Amber Fort" })).not.toBeInTheDocument());
    expect(sent()).toEqual({ action: "remove", revision: 0 });
    expect(screen.getAllByText(money(1_234_500, "INR")).length).toBeGreaterThan(0);
    expect(await screen.findByText(/Amber Fort removed/)).toBeInTheDocument();
  });

  it("sends only what changed: time, note and pin", async () => {
    const after = edited((v) => {
      Object.assign(v.days[0]!.slots[0]!, { start: "10:15", note: "Book tickets online", pinned: true });
    });
    open({ [PATCH]: ok(after) });
    const form = await editAmber();

    fireEvent.change(form.getByLabelText("Start time"), { target: { value: "10:15" } });
    fireEvent.change(form.getByLabelText("Your note"), { target: { value: "Book tickets online" } });
    fireEvent.click(form.getByRole("checkbox", { name: /Pin this stop/ }));
    fireEvent.click(form.getByRole("button", { name: "Save" }));

    const card = within(await screen.findByRole("article", { name: "Amber Fort" }));
    expect(await card.findByText("Book tickets online")).toBeInTheDocument();
    expect(sent()).toEqual({ action: "update", start: "10:15", note: "Book tickets online", pinned: true, revision: 0 });
    expect(card.getByText("Pinned")).toBeInTheDocument();
    expect(card.getByText("10:15")).toBeInTheDocument();
    await waitFor(() => expect(card.getByRole("button", { name: "Edit Amber Fort" })).toHaveFocus());
  });

  it("saves nothing when nothing changed, and refuses a time it can't read", async () => {
    const { calls } = open({});
    let form = await editAmber();
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(calls).not.toContain(PATCH);

    form = await editAmber();
    fireEvent.change(form.getByLabelText("Start time"), { target: { value: "" } });
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(form.getByText("Enter a time like 09:30.")).toBeInTheDocument();
    expect(calls).not.toContain(PATCH);
  });

  it("says so when the plan changed in the meantime", async () => {
    open({ [PATCH]: apiError(409, "version_changed", "This version changed.") });
    const form = await editAmber();
    fireEvent.click(form.getByRole("checkbox", { name: /Pin this stop/ }));
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await form.findByRole("alert")).toHaveTextContent("This plan changed since you opened it");
  });

  it("goes to review when an approved plan, edited, becomes a new version", async () => {
    const approved = jaipurTrip();
    const next = edited((v) => v.days[0]!.slots.shift(), { id: "v2", version: 2, revision: 0 });
    const { router } = open({ [PATCH]: ok(next), "GET /versions/v2": ok(next) }, { trip: approved });
    const form = await editAmber();
    fireEvent.click(form.getByRole("button", { name: "Remove stop" }));
    fireEvent.click(form.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1/review"));
  });

  it("offers no controls to the demo, on an older version, or while a plan is made", async () => {
    for (const [trip, user] of [
      [reviewing, DEMO],
      [jaipurTrip({ current_version_id: "v2" }), ASHA], // v1 approved, a newer one current
      [jaipurTrip({ status: "planning", active_job_id: "j1" }), ASHA],
    ] as const) {
      open({}, { trip, user });
      expect(await screen.findByRole("article", { name: "Amber Fort" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /^(Edit|Move) / })).not.toBeInTheDocument();
      cleanup();
      vi.unstubAllGlobals();
      setAccessToken(null);
    }
  });
});

describe("Reordering stops from the keyboard (T-203)", () => {
  const moved = () =>
    edited((v) => {
      const amber = v.days[0]!.slots.shift()!;
      v.days[1]!.slots.unshift({ ...amber, start: "09:30" });
    });
  const status = () => screen.getAllByRole("status").map((s) => s.textContent).join(" ");

  it("picks a stop up with Space, moves it across days with the arrow keys, and drops it", async () => {
    open({ [PATCH]: ok(moved()) });
    const handle = await screen.findByRole("button", { name: "Move Amber Fort" });
    expect(handle).toHaveAccessibleDescription(/Press Space or Enter to pick up/);
    handle.focus();

    fireEvent.keyDown(handle, { key: " " });
    expect(handle).toHaveAttribute("aria-pressed", "true");
    expect(status()).toMatch("Amber Fort picked up. Day 1, position 1 of 2");

    fireEvent.keyDown(handle, { key: "ArrowDown" });
    expect(status()).toMatch("Day 1, position 2 of 2");
    fireEvent.keyDown(handle, { key: "ArrowDown" });
    expect(status()).toMatch("Day 2, position 1 of 3");
    expect(screen.getByText(/Moving to Day 2, position 1 of 3/)).toBeInTheDocument();

    fireEvent.keyDown(handle, { key: " " });
    await waitFor(() => expect(status()).toMatch("Amber Fort moved to day 2"));
    expect(sent()).toEqual({ action: "move", day: 2, index: 0, revision: 0 });
    const day2 = within(document.getElementById("day-2")!);
    expect(day2.getByRole("article", { name: "Amber Fort" })).toBeInTheDocument();
  });

  it("stays within the plan at either end, and Escape puts nothing anywhere", async () => {
    const { calls } = open({});
    const handle = await screen.findByRole("button", { name: "Move Amber Fort" });
    fireEvent.keyDown(handle, { key: "Enter" });
    fireEvent.keyDown(handle, { key: "ArrowUp" });
    expect(status()).toMatch("Day 1, position 1 of 2");
    fireEvent.keyDown(handle, { key: "Escape" });
    expect(status()).toMatch("Move cancelled. Amber Fort stays where it was.");
    expect(handle).toHaveAttribute("aria-pressed", "false");
    expect(calls).not.toContain(PATCH);

    fireEvent.keyDown(handle, { key: " " });
    fireEvent.keyDown(handle, { key: " " }); // dropped where it was
    expect(status()).toMatch("Amber Fort stays where it was.");
    expect(calls).not.toContain(PATCH);
  });

  it("moves a stop with one pointer, from the editor's Move to (WCAG 2.5.7)", async () => {
    open({ [PATCH]: ok(moved()) });
    const form = await editAmber();
    fireEvent.change(form.getByRole("combobox", { name: "Day" }), { target: { value: "3" } });
    fireEvent.change(form.getByRole("combobox", { name: "Position" }), { target: { value: "2" } });
    expect(form.getByRole("option", { name: "3 of 3" })).toBeInTheDocument();
    fireEvent.click(form.getByRole("button", { name: "Move" }));
    await waitFor(() => expect(sent()).toEqual({ action: "move", day: 3, index: 2, revision: 0 }));
  });

  it("says why a move was refused", async () => {
    open({ [PATCH]: apiError(409, "day_too_full", "That day has no room for this stop.") });
    const handle = await screen.findByRole("button", { name: "Move Amber Fort" });
    fireEvent.keyDown(handle, { key: " " });
    fireEvent.keyDown(handle, { key: "ArrowDown" });
    fireEvent.keyDown(handle, { key: " " });
    await waitFor(() => expect(status()).toMatch("That day has no room for this stop."));
  });
});

describe("Replacing a stop (T-204)", () => {
  const OSM = { type: "osm", name: "OpenStreetMap", status: "verified" } as const;
  const DERIVED = { type: "derived", name: "Calculated: straight-line distance from the stop", status: "estimated" } as const;
  const candidate = (id: string, name: string, metres: number) => ({
    place: { id, name: { value: name, source: OSM }, lat: 26.99, lon: 75.85 },
    category: "attraction",
    duration_min: { value: 60, source: OSM },
    fee: { value: { low_minor: 20000, typical_minor: 20000, high_minor: 20000, currency: "INR" }, source: OSM },
    why: { value: "Fits your interest in history", tag: "history", source: { type: "derived", name: "Travelmet template", status: "estimated" } },
    links: [],
    distance_m: { value: metres, source: DERIVED },
  });
  const NEAR = "GET /trips/t1/candidates?near=act_01";

  it("offers the 3 nearby places and replaces the stop with the one chosen", async () => {
    const after = edited((v) => {
      v.days[0]!.slots[0]!.place.name.value = "Nahargarh Fort";
    });
    open({
      [NEAR]: ok({
        near: "act_01",
        items: [candidate("osm:way/2003", "Panna Meena ka Kund", 550), candidate("osm:way/2001", "Jaigarh Fort", 1100), candidate("osm:way/2002", "Nahargarh Fort", 3300)],
        reason: null,
      }),
      [PATCH]: ok(after),
    });
    const form = await editAmber();
    fireEvent.click(form.getByRole("button", { name: "Replace with a nearby place" }));
    const list = within(await screen.findByRole("region", { name: "Places to go instead of Amber Fort" }));
    expect(await list.findAllByRole("listitem")).toHaveLength(3);
    expect(list.getByText("3.3 km away")).toBeInTheDocument();

    fireEvent.click(list.getByRole("button", { name: "Go to Nahargarh Fort instead" }));
    await waitFor(() => expect(sent()).toEqual({ action: "replace", place_id: "osm:way/2002", revision: 0 }));
    expect(await screen.findByRole("article", { name: "Nahargarh Fort" })).toBeInTheDocument();
  });

  it("says why there is nothing to offer", async () => {
    open({ [NEAR]: ok({ near: "act_01", items: [], reason: "no_candidates_kept" }) });
    const form = await editAmber();
    fireEvent.click(form.getByRole("button", { name: "Replace with a nearby place" }));
    expect(await screen.findByText(/made before other places were kept/)).toBeInTheDocument();
  });
});

describe("Planning one day again (T-205)", () => {
  it("asks first, then starts a regeneration of that day and opens the planning screen", async () => {
    const { calls, router } = open({
      "POST /trips/t1/regenerate": { status: 202, body: { job_id: "j9" } },
    });
    await screen.findByRole("article", { name: "Amber Fort" });
    const day2 = within(document.getElementById("day-2")!);
    fireEvent.click(day2.getByRole("button", { name: "Plan day 2 again" }));
    expect(calls).not.toContain("POST /trips/t1/regenerate");
    expect(day2.getByText(/other days don't change/)).toBeInTheDocument();

    fireEvent.click(day2.getByRole("button", { name: "Plan again" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1/planning/j9"));
    const call = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/regenerate"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ scope: "day", target: 2 });
  });

  it("says why it couldn't start", async () => {
    open({ "POST /trips/t1/regenerate": apiError(429, "rate_limited", "You can plan again in 12 minutes.") });
    await screen.findByRole("article", { name: "Amber Fort" });
    const day1 = within(document.getElementById("day-1")!);
    fireEvent.click(day1.getByRole("button", { name: "Plan day 1 again" }));
    fireEvent.click(day1.getByRole("button", { name: "Plan again" }));
    expect(await day1.findByRole("alert")).toHaveTextContent("You can plan again in 12 minutes.");
  });
});

describe("Changing the whole plan (T-206)", () => {
  it("plans every day again for the chosen wish, after saying what it does", async () => {
    const { calls, router } = open({ "POST /trips/t1/regenerate": { status: 202, body: { job_id: "j7" } } });
    const panel = within(await screen.findByRole("region", { name: "Change the whole plan" }));
    fireEvent.click(panel.getByRole("button", { name: "Cheaper" }));
    expect(panel.getByRole("button", { name: "Cheaper" })).toHaveAttribute("aria-pressed", "true");
    expect(panel.getByText(/Your stay tier stays the same/)).toBeInTheDocument();
    expect(calls).not.toContain("POST /trips/t1/regenerate");

    fireEvent.click(panel.getByRole("button", { name: "Plan it cheaper" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1/planning/j7"));
    const call = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/regenerate"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ scope: "trip", modifier: "cheaper" });
  });

  it("is not offered where the plan can't be changed", async () => {
    open({}, { user: DEMO });
    await screen.findByRole("article", { name: "Amber Fort" });
    expect(screen.queryByRole("region", { name: "Change the whole plan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Plan day/ })).not.toBeInTheDocument();
  });
});
