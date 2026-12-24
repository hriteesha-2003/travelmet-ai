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
      expect(screen.queryByRole("button", { name: /^Edit / })).not.toBeInTheDocument();
      cleanup();
      vi.unstubAllGlobals();
      setAccessToken(null);
    }
  });
});
