// T-210 (TRIP-05, TRIP-06): edit a trip's details with the same form and rules, see
// when its plan is out of date, and delete it after asking.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import type { Trip } from "@/lib/api/generated";
import { ASHA, DEMO, apiError, fakeApi, ok, renderApp, session, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const planned = jaipurTrip({ status: "approved", current_version_id: "v1", approved_version_id: "v1" });

function open(path: string, replies: Record<string, Reply> = {}, { trip = planned, user = ASHA }: { trip?: Trip; user?: typeof ASHA } = {}) {
  const calls = fakeApi({
    "POST /auth/refresh": session(user),
    "GET /trips/t1": ok(trip),
    "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { status: "approved" })),
    "GET /destinations/supported": ok([]),
    ...replies,
  });
  return { calls, router: renderApp(path) };
}

const sentBody = (method: string) => {
  const call = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === method);
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>;
};

afterEach(() => {
  cleanup();
  setAccessToken(null);
});

describe("Editing a trip (TRIP-05)", () => {
  it("starts from the trip, sends what it holds, and says when the plan is out of date", async () => {
    const { router } = open("/trips/t1/edit", { "PATCH /trips/t1": ok({ ...planned, travellers: 3, out_of_date: true }) });
    expect(await screen.findByRole("heading", { name: "Edit your trip" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Increase Travellers" }));
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]!);

    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1"));
    expect(vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === "PATCH")).toHaveLength(1);
    const body = sentBody("PATCH");
    expect(body.travellers).toBe(3);
    expect(body.budget).toEqual(planned.budget);
    expect(body.start_date).toBe(planned.start_date);
    expect(body).not.toHaveProperty("destination"); // unchanged: its tier and zone stay
    expect(await screen.findByText(/plan again to match it/)).toBeInTheDocument();
  });

  it("shows the API's field errors beside the field", async () => {
    open("/trips/t1/edit", {
      "PATCH /trips/t1": {
        status: 422,
        body: {
          error: {
            code: "validation_error",
            message: "Some fields are invalid.",
            details: { fields: [{ loc: ["body", "notes"], msg: "Keep notes under 500 characters.", type: "too_long" }] },
          },
        },
      },
    });
    await screen.findByRole("heading", { name: "Edit your trip" });
    fireEvent.click(screen.getAllByRole("button", { name: /^Save/ })[0]!);
    expect(await screen.findByText("Keep notes under 500 characters.")).toBeInTheDocument();
  });

  it("is offered on the trip page, but not to the demo or while planning", async () => {
    open("/trips/t1");
    expect(await screen.findByRole("link", { name: "Edit trip" })).toHaveAttribute("href", "/trips/t1/edit");
    cleanup();
    open("/trips/t1", {}, { user: DEMO });
    await screen.findByText("City Palace");
    expect(screen.queryByRole("link", { name: "Edit trip" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete trip" })).toBeNull();
  });
});

describe("An out-of-date plan", () => {
  it("says the details changed and offers to plan again", async () => {
    open("/trips/t1", {}, { trip: { ...planned, out_of_date: true } });
    expect(await screen.findByText(/details changed after this plan was made/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Plan the trip/ })).toBeInTheDocument();
  });
});

describe("Deleting a trip (TRIP-06)", () => {
  it("asks first, then deletes and goes to the dashboard", async () => {
    const { calls, router } = open("/trips/t1", {
      "DELETE /trips/t1": { status: 204 },
      "GET /trips": ok({ items: [], next_cursor: null }),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Delete trip" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete your trip to Jaipur?" });
    expect(calls).not.toContain("DELETE /trips/t1");

    fireEvent.click(within(dialog).getByRole("button", { name: "Delete the trip" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/dashboard"));
    expect(calls).toContain("DELETE /trips/t1");
  });

  it("keeps the trip when asked to, and explains a refusal", async () => {
    const { calls } = open("/trips/t1", {
      "DELETE /trips/t1": apiError(409, "job_running", "A plan is being made for this trip. Stop it or wait, then delete the trip."),
    });
    fireEvent.click(await screen.findByRole("button", { name: "Delete trip" }));
    let dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep the trip" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls).not.toContain("DELETE /trips/t1");

    fireEvent.click(screen.getByRole("button", { name: "Delete trip" }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete the trip" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("A plan is being made for this trip.");
  });
});
