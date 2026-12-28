// T-408 check: a public link hides private data and edit controls (ITIN-07, ITIN-08,
// S13, AC-25). The page half: what a shared trip shows, and the owner's share and
// export controls. The API half (what a link sends at all) is tests/unit/test_sharing.py.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { SharedPlan, Trip, VersionRead } from "@/lib/api/generated";
import { apiError, ASHA, DEMO, download, fakeApi, ok, renderApp, session, SIGNED_OUT, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip, sharedPlan } from "@/test/fixtures";

const TOKEN = "k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X";
const NOTE = "Door code 4417 at the guesthouse";

/** The owner's version: the first stop has their note and their pin. */
function ownVersion(): VersionRead {
  const version = goldenVersion("jaipur_proposed", { status: "approved" });
  const first = version.days[0]!.slots[0]!;
  version.days[0]!.slots[0] = { ...first, note: NOTE, pinned: true };
  return version;
}

/** Every button but those that only show where a value came from, or why it is missing (§14). */
const controls = () =>
  screen
    .getAllByRole("button")
    .filter((b) => !/^(Source|Unavailable): /.test(b.getAttribute("aria-label") ?? ""))
    .map((b) => b.textContent);

const stopNames = (plan: SharedPlan) => plan.plan.flatMap((day) => day.slots.map((s) => s.place.name.value!));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setAccessToken(null);
});

describe("a shared trip (S13)", () => {
  it("shows the plan to someone who isn't signed in, with no way to change it", async () => {
    const plan = sharedPlan();
    const calls = fakeApi({ "POST /auth/refresh": SIGNED_OUT, [`GET /shared/${TOKEN}`]: ok(plan) });
    renderApp(`/shared/${TOKEN}`);

    expect(await screen.findByRole("heading", { level: 1, name: "Jaipur" })).toBeInTheDocument();
    expect(screen.getByText("A shared trip · read-only")).toBeInTheDocument();
    for (const name of stopNames(plan)) expect(screen.getByRole("article", { name })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What it costs" })).toBeInTheDocument();

    // No edit controls: the only button that does anything shows the map.
    expect(controls()).toEqual(["Show the map"]);
    // Nothing of the traveller's: no note, no budget, nothing left or over.
    for (const text of [/Your note/, /Your budget/, /^Left$/, /Over by/, /Pinned/]) {
      expect(screen.queryByText(text)).not.toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: "Plan your own" })).toHaveAttribute("href", "/register");
    expect(document.head.querySelector('meta[name="robots"]')).toHaveAttribute("content", "noindex, nofollow");
    // The page asks for the shared plan and nothing else of anyone's.
    expect(calls.filter((call) => !["POST /auth/refresh", "GET /health"].includes(call))).toEqual([
      `GET /shared/${TOKEN}`,
    ]);
  });

  it("says the same for every link that leads nowhere, and asks only once", async () => {
    const calls = fakeApi({
      "POST /auth/refresh": SIGNED_OUT,
      "GET /shared/stopped": apiError(404, "share_not_found", "This link doesn't work."),
    });
    renderApp("/shared/stopped");

    expect(await screen.findByRole("alert")).toHaveTextContent(/This link doesn't work/);
    expect(screen.getByRole("alert")).toHaveTextContent(/stopped sharing the trip/);
    expect(calls.filter((call) => call === "GET /shared/stopped")).toHaveLength(1);
  });

  it("calls the traveller's own estimates theirs, not the reader's", async () => {
    const plan = sharedPlan();
    const first = plan.plan[0]!.slots[0]!;
    plan.plan[0]!.slots[0] = {
      ...first,
      cost: { ...first.cost, source: { type: "user_input", name: "Your estimate", status: "estimated" } },
    };
    fakeApi({ "POST /auth/refresh": SIGNED_OUT, [`GET /shared/${TOKEN}`]: ok(plan) });
    renderApp(`/shared/${TOKEN}`);

    const card = await screen.findByRole("article", { name: first.place.name.value! });
    expect(within(card).getByRole("button", { name: "Source: Traveller's estimate" })).toBeInTheDocument();
    expect(screen.queryByText("Your estimate")).not.toBeInTheDocument();
  });

  it("asks a signed-in traveller to plan a trip of their own", async () => {
    fakeApi({ "POST /auth/refresh": session(ASHA), [`GET /shared/${TOKEN}`]: ok(sharedPlan()) });
    renderApp(`/shared/${TOKEN}`);

    expect(await screen.findByRole("link", { name: "Plan your own" })).toHaveAttribute("href", "/trips/new");
  });
});

/** The trip page, signed in, with its plan and the share routes. */
function ownTrip(over: Partial<Trip> = {}, replies: Record<string, Reply> = {}, user = ASHA): string[] {
  return fakeApi({
    "POST /auth/refresh": session(user),
    "GET /trips/t1": ok(jaipurTrip(over)),
    "GET /versions/v1": ok(ownVersion()),
    "GET /trips/t1/share": ok({ token: null, created_at: null }),
    ...replies,
  });
}

async function openDialog() {
  fireEvent.click(await screen.findByRole("button", { name: "Share or export" }));
  return screen.findByRole("dialog", { name: "Share or export" });
}

describe("sharing and exporting a trip (the owner)", () => {
  it("makes a link, copies it, and stops sharing", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const calls = ownTrip(
      {},
      {
        "POST /trips/t1/share": ok({ token: TOKEN, created_at: "2026-12-24T09:00:00Z" }),
        "DELETE /trips/t1/share": { status: 204 },
      },
    );
    renderApp("/trips/t1");
    const dialog = await openDialog();

    fireEvent.click(await within(dialog).findByRole("button", { name: "Create a link" }));
    const url = new URL(`/shared/${TOKEN}`, window.location.origin).href;
    const field = await within(dialog).findByLabelText("Anyone with this link can see the plan");
    expect(field).toHaveValue(url);
    await waitFor(() => expect(field).toHaveFocus()); // the new link, not the page

    fireEvent.click(within(dialog).getByRole("button", { name: "Copy link" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(url));

    fireEvent.click(within(dialog).getByRole("button", { name: "Stop sharing" }));
    const again = await within(dialog).findByRole("button", { name: "Create a link" });
    await waitFor(() => expect(again).toHaveFocus());
    expect(calls).toContain("DELETE /trips/t1/share");
  });

  it("can't share a trip before a plan is approved", async () => {
    const calls = ownTrip({ status: "in_review", approved_version_id: null });
    renderApp("/trips/t1");
    const dialog = await openDialog();

    expect(within(dialog).getByText(/Approve a plan first/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Create a link" })).not.toBeInTheDocument();
    expect(calls).not.toContain("GET /trips/t1/share");
  });

  it("lets the demo export, not share", async () => {
    ownTrip({}, {}, DEMO);
    renderApp("/trips/t1");
    const dialog = await openDialog();

    expect(await within(dialog).findByText("The demo can't make share links.")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Create a link" })).not.toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Save as PDF" })).toHaveAttribute("href", "/trips/t1/print");
    expect(within(dialog).getByRole("button", { name: "Add to calendar (.ics)" })).toBeEnabled();
  });

  it("saves the plan as a calendar file, under the name the API gives", async () => {
    const file = "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n";
    ownTrip({}, { "GET /versions/v1/export.ics": download(file, "text/calendar", "jaipur-2027-02-10.ics") });
    const blobs: Blob[] = [];
    vi.stubGlobal(
      "URL",
      Object.assign(URL, {
        createObjectURL: vi.fn((blob: Blob) => (blobs.push(blob), "blob:ics")),
        revokeObjectURL: vi.fn(),
      }),
    );
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    renderApp("/trips/t1");
    const dialog = await openDialog();

    fireEvent.click(within(dialog).getByRole("button", { name: "Add to calendar (.ics)" }));
    await waitFor(() => expect(clicked).toHaveBeenCalledTimes(1));
    const link = clicked.mock.contexts[0] as HTMLAnchorElement;
    expect(link.download).toBe("jaipur-2027-02-10.ics");
    expect(link.href).toBe("blob:ics");
    expect(await blobs[0]!.text()).toBe(file);
  });

  it("prints the plan as the PDF, with the traveller's own notes and budget", async () => {
    ownTrip();
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    renderApp("/trips/t1/print");

    expect(await screen.findByRole("heading", { level: 1, name: "Jaipur" })).toBeInTheDocument();
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(screen.getByText("Your budget")).toBeInTheDocument();
    // Read-only: the only button that does anything saves the PDF.
    expect(controls()).toEqual(["Save as PDF"]);

    fireEvent.click(screen.getByRole("button", { name: "Save as PDF" }));
    expect(print).toHaveBeenCalledTimes(1);
  });
});
