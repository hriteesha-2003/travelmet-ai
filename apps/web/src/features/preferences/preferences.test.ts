import { describe, expect, it } from "vitest";

import type { PreferencesRead } from "@/lib/api/generated";

import { amountText, complete, formFromPreferences, NO_PREFERENCES } from "./preferences";

describe("formFromPreferences (PREF-03, T-106)", () => {
  it("gives nothing when nothing is saved, so the form keeps its own defaults", () => {
    expect(formFromPreferences(undefined)).toEqual({});
    expect(formFromPreferences(NO_PREFERENCES)).toEqual({});
  });

  it("takes what was saved, and the first style for a trip's one style", () => {
    expect(
      formFromPreferences({
        ...NO_PREFERENCES,
        styles: ["cultural", "foodie"],
        interests: ["history", "food"],
        pace: "relaxed",
        stay_tier: "budget",
        transport: "public_transit",
        budget_band: "tight",
        access_flags: ["step_free"],
      }),
    ).toEqual({
      style: "cultural",
      interests: ["history", "food"],
      pace: "relaxed",
      stayTier: "budget",
      transport: "public_transit",
    });
  });

  it("fills every field the API leaves out", () => {
    expect(complete({ pace: "packed" })).toEqual({ ...NO_PREFERENCES, pace: "packed" });
  });

  it("keeps only the preference fields, so a read's saved_at is never sent back (T-309)", () => {
    const read: PreferencesRead = { ...NO_PREFERENCES, pace: "packed", saved_at: "2026-12-24T09:00:00Z" };
    expect(complete(read)).toEqual({ ...NO_PREFERENCES, pace: "packed" });
  });
});

describe("amountText", () => {
  it("writes an amount as the budget field takes it", () => {
    expect(amountText(1_300_100, "INR")).toBe("13001");
    expect(amountText(1_300_150, "INR")).toBe("13001.50");
    expect(amountText(13_002, "JPY")).toBe("13002");
  });
});
