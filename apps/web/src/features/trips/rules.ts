/**
 * Trip rules on the client (TRIP-01, TRIP-02): the same rules the API applies in
 * apps/api/app/modules/trips, so the form catches mistakes before sending.
 *
 * Kept honest two ways (T-110):
 * - rules.test.ts checks these lists and limits against the OpenAPI contract;
 * - both this file and the API run packages/contracts/fixtures/trip-validation.json
 *   and must report every bad input on the same field.
 */

import type { Budget, TripCreate } from "@/lib/api/generated";

export const LIMITS = {
  minDays: 1,
  maxDays: 7, // P0 (D-24); the server may allow 14 (TRIP-10): see useMaxDays
  longestDays: 14, // the most any server allows (TRIP-10)
  minTravellers: 1,
  maxTravellers: 10,
  maxInterests: 5,
  maxNotes: 500,
  maxOrigin: 100,
  maxMonthsAhead: 18,
  maxBudgetMinor: 10 ** 12,
} as const;

export type Style = TripCreate["style"];
export type Interest = TripCreate["interests"][number];
export type Pace = TripCreate["pace"];
export type StayTier = TripCreate["stay_tier"];
export type Transport = TripCreate["transport"];
export type Currency = Budget["currency"];

export const STYLES = ["cultural", "foodie", "outdoors", "budget", "family"] as const satisfies readonly Style[];
export const INTERESTS = [
  "history",
  "culture",
  "art",
  "food",
  "nature",
  "shopping",
  "photography",
  "nightlife",
] as const satisfies readonly Interest[];
export const PACES = ["relaxed", "balanced", "packed"] as const satisfies readonly Pace[];
export const STAY_TIERS = ["budget", "mid_range", "premium"] as const satisfies readonly StayTier[];
export const TRANSPORTS = ["walking", "public_transit", "taxi", "mixed"] as const satisfies readonly Transport[];
// prettier-ignore
export const CURRENCIES = [
  "AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD",
  "HUF", "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD",
  "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
] as const satisfies readonly Currency[];
const ZERO_DECIMAL: ReadonlySet<string> = new Set(["ISK", "JPY", "KRW"]);

/** Digits after the decimal point for a currency's minor unit (paise, cents, none for yen). */
export function minorDigits(currency: string): number {
  return ZERO_DECIMAL.has(currency) ? 0 : 2;
}

/** The fields the API reports errors on: the top level of the request body. */
export type TripField =
  | "destination"
  | "origin"
  | "start_date"
  | "days"
  | "travellers"
  | "budget"
  | "style"
  | "interests"
  | "pace"
  | "stay_tier"
  | "transport"
  | "notes"
  | "cost_assumptions";
export type FieldErrors = Partial<Record<TripField, string>>;

// --- dates -----------------------------------------------------------------------------

/** Today's date ("YYYY-MM-DD") in an IANA time zone. Throws RangeError for an unknown zone. */
export function todayIn(timeZone: string, now: Date): string {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}

/** Same day `months` later, clamped to the month's last day (as the API's add_months). */
export function addMonthsIso(iso: string, months: number): string {
  const [y, m, d] = iso.split("-").map(Number) as [number, number, number];
  const index = m - 1 + months;
  const year = y + Math.floor(index / 12);
  const month = (index % 12) + 1;
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return `${year}-${String(month).padStart(2, "0")}-${String(Math.min(d, lastDay)).padStart(2, "0")}`;
}

function isRealDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split("-").map(Number) as [number, number, number];
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d;
}

/** The start-date window at the destination (TRIP-02), or null if its zone is unknown. */
export function startDateWindow(timeZone: string | null | undefined, now: Date): { from: string; to: string } | null {
  if (!timeZone) return null;
  try {
    const from = todayIn(timeZone, now);
    return { from, to: addMonthsIso(from, LIMITS.maxMonthsAhead) };
  } catch {
    return null;
  }
}

// --- the rules -------------------------------------------------------------------------

const isInt = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v);
const has = <T extends string>(list: readonly T[], v: unknown): v is T => list.includes(v as T);

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function checkDestination(value: unknown, now: Date): string | undefined {
  const d = record(value);
  if (!d) return "Choose a destination from the list.";
  const inRange = (v: unknown, limit: number) => typeof v === "number" && Math.abs(v) <= limit;
  if (typeof d.name !== "string" || !d.name.trim() || !inRange(d.lat, 90) || !inRange(d.lon, 180)) {
    return "Choose a destination from the list.";
  }
  if (!startDateWindow(record(d.time_zone)?.value as string | null, now)) {
    return "We couldn't work out this place's time zone. Pick another search result.";
  }
  return undefined;
}

function checkStartDate(value: unknown, destination: unknown, now: Date): string | undefined {
  if (value === undefined || value === null || value === "") return "Choose your travel dates.";
  if (!isRealDate(value)) return "Choose a valid date.";
  const window = startDateWindow(record(record(destination)?.time_zone)?.value as string | null, now);
  if (!window) return undefined; // reported on the destination instead
  if (value < window.from) return "Pick today or a later date.";
  if (value > window.to) return `Pick a date within ${LIMITS.maxMonthsAhead} months.`;
  return undefined;
}

function checkBudget(value: unknown): string | undefined {
  const b = record(value);
  if (!b || !has(CURRENCIES, b.currency)) return "Choose a currency from the list.";
  const amount = b.amount_minor;
  if (typeof amount !== "number" || Number.isNaN(amount)) return "Enter your budget.";
  if (!Number.isInteger(amount)) return "Enter a whole amount.";
  if (amount <= 0) return "Enter an amount above zero.";
  if (amount > LIMITS.maxBudgetMinor) return "That amount is too large.";
  return undefined;
}

function checkInterests(value: unknown): string | undefined {
  if (!Array.isArray(value) || value.length === 0) return "Pick at least one interest.";
  if (value.length > LIMITS.maxInterests) return `Pick up to ${LIMITS.maxInterests} interests.`;
  if (!value.every((v) => has(INTERESTS, v))) return "Pick interests from the list.";
  if (new Set(value).size !== value.length) return "Pick each interest once.";
  return undefined;
}

function checkText(value: unknown, max: number, what: string): string | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value !== "string") return `Enter ${what} as text.`;
  return value.trim().length > max ? `Use at most ${max} characters.` : undefined;
}

/**
 * Every rule the API applies to POST /trips, on the request body. Returns one message
 * per invalid field; an empty object means the API should accept it.
 */
export function validateTrip(body: unknown, now: Date, maxDays: number = LIMITS.maxDays): FieldErrors {
  const b = record(body) ?? {};
  const errors: FieldErrors = {};
  const set = (field: TripField, message: string | undefined) => {
    if (message) errors[field] = message;
  };

  set("destination", checkDestination(b.destination, now));
  set("start_date", checkStartDate(b.start_date, b.destination, now));
  set(
    "days",
    isInt(b.days) && b.days >= LIMITS.minDays && b.days <= maxDays
      ? undefined
      : `Trips can be ${LIMITS.minDays} to ${maxDays} days.`,
  );
  set(
    "travellers",
    isInt(b.travellers) && b.travellers >= LIMITS.minTravellers && b.travellers <= LIMITS.maxTravellers
      ? undefined
      : `Choose ${LIMITS.minTravellers} to ${LIMITS.maxTravellers} travellers.`,
  );
  set("budget", checkBudget(b.budget));
  set("style", has(STYLES, b.style) ? undefined : "Choose a travel style.");
  set("interests", checkInterests(b.interests));
  set("pace", has(PACES, b.pace) ? undefined : "Choose a pace.");
  set("stay_tier", has(STAY_TIERS, b.stay_tier) ? undefined : "Choose where you'd like to stay.");
  set("transport", has(TRANSPORTS, b.transport) ? undefined : "Choose how you'll get around.");
  set("notes", checkText(b.notes, LIMITS.maxNotes, "notes"));
  set("origin", checkText(b.origin, LIMITS.maxOrigin, "where you're starting from"));
  return errors;
}

// --- money input -----------------------------------------------------------------------

export type ParsedAmount = { minor: number; error?: undefined } | { minor?: undefined; error: string };

/**
 * What the user typed, in major units ("25,000" or "25000.50"), as minor units for the
 * API (2500000, 2500050). Typing problems come back as a message for the budget field.
 */
export function parseAmount(text: string, currency: string): ParsedAmount {
  const cleaned = text.replace(/[\s,]/g, "");
  if (!cleaned) return { error: "Enter your budget." };
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return { error: "Enter a number, like 25000." };
  const [whole = "0", fraction = ""] = cleaned.split(".");
  const digits = minorDigits(currency);
  if (fraction.length > digits) {
    return { error: digits === 0 ? `${currency} amounts have no decimal places.` : `Use at most ${digits} decimal places.` };
  }
  return { minor: Number(whole) * 10 ** digits + Number(fraction.padEnd(digits, "0") || "0") };
}
