// Golden itinerary fixtures, shared with the API's schema tests (T-127).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import type { SharedPlan, Trip, VersionRead } from "@/lib/api/generated";

export type GoldenName = "jaipur_proposed" | "jaipur_needs_review";

export const GOLDEN: GoldenName[] = ["jaipur_proposed", "jaipur_needs_review"];

// A plain path: Vite would turn `new URL(\`…\`, import.meta.url)` into an asset URL.
const DIR = join(dirname(fileURLToPath(import.meta.url)), "../../../../packages/contracts/fixtures/itinerary");

/** A golden fixture as `GET /versions/{id}` returns it (the stored version plus its id). */
export function goldenVersion(name: GoldenName, over: Partial<VersionRead> = {}): VersionRead {
  const stored = JSON.parse(readFileSync(join(DIR, `${name}.json`), "utf-8")) as Omit<VersionRead, "id">;
  return { id: "v1", ...stored, ...over };
}

/** The Jaipur trip the fixtures were planned for. */
export function jaipurTrip(over: Partial<Trip> = {}): Trip {
  return {
    id: "t1",
    destination: {
      slug: "jaipur",
      name: "Jaipur",
      region: "Rajasthan",
      country: "India",
      country_code: "IN",
      lat: 26.9,
      lon: 75.8,
      osm_id: null,
      tz: "Asia/Kolkata",
      tier: "curated",
      source: { type: "curated", name: "Travelmet", status: "verified" },
    },
    origin: null,
    start_date: "2027-02-10",
    end_date: "2027-02-12",
    days: 3,
    travellers: 2,
    budget: { amount_minor: 5_000_000, currency: "INR" },
    style: "cultural",
    interests: ["history", "photography", "food"],
    pace: "balanced",
    stay_tier: "mid_range",
    transport: "mixed",
    notes: null,
    status: "approved",
    group: "upcoming",
    current_version_id: "v1",
    approved_version_id: "v1",
    out_of_date: false,
    active_job_id: null,
    created_at: "2026-12-16T00:00:00Z",
    updated_at: "2026-12-16T00:00:00Z",
    ...over,
  };
}

/** What `GET /shared/{token}` sends for the Jaipur plan (T-408): field by field, as the API builds it. */
export function sharedPlan(): SharedPlan {
  const version = goldenVersion("jaipur_proposed");
  const trip = jaipurTrip();
  const budget = version.budget!;
  return {
    destination: trip.destination,
    start_date: trip.start_date,
    end_date: trip.end_date,
    days: trip.days,
    travellers: trip.travellers,
    fx: version.fx ?? null,
    plan: version.days.map((day) => ({ ...day, slots: day.slots.map((s) => ({ ...s, note: null, pinned: false })) })),
    cost: {
      typical_minor: budget.typical_minor,
      low_minor: budget.low_minor,
      high_minor: budget.high_minor,
      currency: budget.currency,
      per_person_minor: budget.per_person_minor,
      unknown_items: budget.unknown_items,
      lines: budget.lines ?? [],
    },
    shared_at: "2026-12-24T09:00:00Z",
  };
}
