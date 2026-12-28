// @vitest-environment node
/**
 * T-110 check, client half: "client and server reject the same bad inputs" (TRIP-02).
 *
 * The same cases run through the API in apps/api/tests/unit/test_trip_rules_shared.py.
 * A second test pins this file's lists and limits to the OpenAPI contract, so a rule
 * changed on one side only fails CI.
 */
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import {
  CURRENCIES,
  INTERESTS,
  LIMITS,
  PACES,
  STAY_TIERS,
  STYLES,
  TRANSPORTS,
  addMonthsIso,
  parseAmount,
  todayIn,
  validateTrip,
} from "./rules";

const read = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf-8"));
const CASES = read("../../../../../packages/contracts/fixtures/trip-validation.json") as {
  now: string;
  valid: Record<string, unknown>;
  rejected: { name: string; set: Record<string, unknown>; field: string }[];
  accepted: { name: string; set: Record<string, unknown> }[];
};
const NOW = new Date(CASES.now);

/** The valid body with dotted-path changes applied; null removes the field. */
function build(patch: Record<string, unknown>): Record<string, unknown> {
  const body = structuredClone(CASES.valid);
  for (const [path, value] of Object.entries(patch)) {
    const keys = path.split(".");
    const last = keys.pop()!;
    let target = body as Record<string, unknown>;
    for (const key of keys) target = target[key] as Record<string, unknown>;
    if (value === null) delete target[last];
    else target[last] = value;
  }
  return body;
}

describe("shared trip rules (packages/contracts/fixtures/trip-validation.json)", () => {
  it.each(CASES.rejected)("rejects $name on $field", ({ set, field }) => {
    expect(Object.keys(validateTrip(build(set), NOW))).toEqual([field]);
  });

  it.each(CASES.accepted)("accepts $name", ({ set }) => {
    expect(validateTrip(build(set), NOW)).toEqual({});
  });
});

describe("the contract and these rules agree", () => {
  const spec = read("../../../../../packages/contracts/openapi.json");
  const schemas = spec.components.schemas;
  const trip = schemas.TripCreate.properties;
  const enumOf = (prop: { enum?: string[]; items?: { enum?: string[] } }) =>
    [...(prop.enum ?? prop.items?.enum ?? [])].sort();

  it("offers the same choices", () => {
    expect(enumOf(trip.style)).toEqual([...STYLES].sort());
    expect(enumOf(trip.interests)).toEqual([...INTERESTS].sort());
    expect(enumOf(trip.pace)).toEqual([...PACES].sort());
    expect(enumOf(trip.stay_tier)).toEqual([...STAY_TIERS].sort());
    expect(enumOf(trip.transport)).toEqual([...TRANSPORTS].sort());
    expect(enumOf(schemas.Budget.properties.currency)).toEqual([...CURRENCIES].sort());
  });

  it("uses the same limits", () => {
    // The schema allows the hard cap (TRIP-10); the server applies 7 unless long trips are
    // on, and says which at GET /trips/limits (T-215).
    expect([trip.days.minimum, trip.days.maximum]).toEqual([LIMITS.minDays, LIMITS.longestDays]);
    expect([trip.travellers.minimum, trip.travellers.maximum]).toEqual([
      LIMITS.minTravellers,
      LIMITS.maxTravellers,
    ]);
    expect([trip.interests.minItems, trip.interests.maxItems]).toEqual([1, LIMITS.maxInterests]);
    const maxLength = (p: { anyOf?: { maxLength?: number }[] }) =>
      p.anyOf?.find((o) => o.maxLength)?.maxLength;
    expect(maxLength(trip.notes)).toBe(LIMITS.maxNotes);
    expect(maxLength(trip.origin)).toBe(LIMITS.maxOrigin);
    expect(schemas.Budget.properties.amount_minor.maximum).toBe(LIMITS.maxBudgetMinor);
  });
});

describe("dates", () => {
  it("knows today differs by time zone", () => {
    expect(todayIn("Asia/Kolkata", NOW)).toBe("2026-12-17");
    expect(todayIn("America/New_York", NOW)).toBe("2026-12-16");
  });

  it.each([
    ["2026-12-17", 18, "2028-06-17"],
    ["2026-08-31", 18, "2028-02-29"],
    ["2027-08-31", 18, "2029-02-28"],
    ["2026-01-15", 11, "2026-12-15"],
  ])("adds months like the API (%s + %i)", (from, months, expected) => {
    expect(addMonthsIso(from, months)).toBe(expected);
  });
});

describe("parseAmount", () => {
  it.each([
    ["25000", "INR", 2_500_000],
    ["25,000.5", "INR", 2_500_050],
    [" 1 200.75 ", "SGD", 120_075],
    ["90000", "JPY", 90_000],
    ["0", "INR", 0],
  ])("%s %s → %i minor units", (text, currency, minor) => {
    expect(parseAmount(text, currency)).toEqual({ minor });
  });

  it.each([
    ["", "INR", "Enter your budget."],
    ["abc", "INR", "Enter a number, like 25000."],
    ["-50", "INR", "Enter a number, like 25000."],
    ["10.555", "INR", "Use at most 2 decimal places."],
    ["10.5", "JPY", "JPY amounts have no decimal places."],
  ])("%s %s → %s", (text, currency, error) => {
    expect(parseAmount(text, currency)).toEqual({ error });
  });
});
