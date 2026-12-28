// T-212 (PLAN-17): "Request changes" sends the note and the chosen days, then follows
// the re-plan on the planning screen. The note goes to the Planner as data (API side).
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setAccessToken } from "@/lib/api/client";
import { ASHA, apiError, fakeApi, ok, renderApp, session, type Reply } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

const reviewing = jaipurTrip({ status: "in_review", approved_version_id: null });

function open(replies: Record<string, Reply> = {}) {
  const calls = fakeApi({
    "POST /auth/refresh": session(ASHA),
    "GET /trips/t1": ok(reviewing),
    "GET /versions/v1": ok(goldenVersion("jaipur_proposed", { trip_id: "t1" })),
    ...replies,
  });
  return { calls, router: renderApp("/trips/t1/review") };
}

const sent = () => {
  const call = vi.mocked(fetch).mock.calls.find(([url, init]) => String(url).endsWith("/review") && init?.method === "POST");
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>;
};

afterEach(() => {
  cleanup();
  setAccessToken(null);
});

describe("Request changes (S7)", () => {
  it("sends the note and the days left ticked, then opens the planning screen", async () => {
    const { router } = open({ "POST /versions/v1/review": { status: 202, body: { job_id: "j9" } } });
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    const panel = screen.getByRole("region", { name: "Request changes" });

    fireEvent.change(within(panel).getByLabelText("What should change?"), { target: { value: "  More street food  " } });
    fireEvent.click(within(panel).getByRole("checkbox", { name: "Day 1" })); // untick
    fireEvent.click(within(panel).getByRole("checkbox", { name: "Day 3" })); // untick
    fireEvent.click(within(panel).getByRole("button", { name: "Plan day 2 again" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/trips/t1/planning/j9"));
    expect(sent()).toEqual({ decision: "request_changes", note: "More street food", days: [2] });
  });

  it("sends no day list when every day is ticked", async () => {
    open({ "POST /versions/v1/review": { status: 202, body: { job_id: "j9" } } });
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    fireEvent.change(screen.getByLabelText("What should change?"), { target: { value: "Slower" } });
    fireEvent.click(screen.getByRole("button", { name: "Plan the trip again" }));
    await waitFor(() => expect(sent()).toEqual({ decision: "request_changes", note: "Slower" }));
  });

  it("asks for a note and a day before sending anything", async () => {
    const { calls } = open();
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    for (const d of [1, 2, 3]) fireEvent.click(screen.getByRole("checkbox", { name: `Day ${d}` }));
    fireEvent.click(screen.getByRole("button", { name: /again$/ }));
    expect(screen.getByText("Say what you'd like changed.")).toBeInTheDocument();
    expect(screen.getByText("Pick at least one day.")).toBeInTheDocument();
    expect(screen.getByLabelText("What should change?")).toHaveAttribute("aria-invalid", "true");
    expect(calls.filter((c) => c.startsWith("POST /versions"))).toEqual([]);
  });

  it("says why it was refused", async () => {
    open({ "POST /versions/v1/review": apiError(429, "rate_limited", "You can plan again in 12 minutes.") });
    fireEvent.click(await screen.findByRole("button", { name: "Request changes" }));
    fireEvent.change(screen.getByLabelText("What should change?"), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Plan the trip again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You can plan again in 12 minutes.");
  });
});
