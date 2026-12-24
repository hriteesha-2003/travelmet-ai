import { addDays, format } from "date-fns";
import type { DateRange } from "react-day-picker";

import { CURRENCIES, type Currency, LIMITS, parseAmount } from "./rules";
import { EMPTY_FORM, type TripForm, localDate, tripDays } from "./trip-form";

/**
 * The landing page's search, handed to Create Trip in the URL (S1 → S5, DISC-01, T-132).
 * In the URL, it survives the sign-in detour: /login?next=/trips/new?… and back.
 *
 * S5 checks every value again, against the destination's own calendar too. A value
 * that S5 couldn't use is dropped here, not guessed or corrected.
 */
export type TripSearch = {
  destination: string; // as typed: S5's search finds the place
  dates: DateRange | undefined;
  travellers: number;
  budget: string; // as typed, in major units
  currency: Currency;
};

export const EMPTY_SEARCH: TripSearch = {
  destination: "",
  dates: undefined,
  travellers: EMPTY_FORM.travellers,
  budget: "",
  currency: EMPTY_FORM.currency,
};

const MAX_QUERY = 100;

/** The Create Trip path for a search, with only the values it has. */
export function createTripPath(search: TripSearch): string {
  const params = new URLSearchParams();
  const destination = search.destination.trim().slice(0, MAX_QUERY);
  if (destination) params.set("destination", destination);
  if (search.dates?.from) {
    params.set("start", format(search.dates.from, "yyyy-MM-dd"));
    params.set("days", String(tripDays(search.dates)));
  }
  params.set("travellers", String(search.travellers));
  if (search.budget.trim()) {
    params.set("budget", search.budget.trim());
    params.set("currency", search.currency);
  }
  return `/trips/new?${params.toString()}`;
}

/** A real yyyy-MM-dd day, or null. */
function isoDay(value: string | null): Date | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const day = localDate(value);
  return format(day, "yyyy-MM-dd") === value ? day : null; // 2027-02-30 is not a day
}

function whole(value: string | null, min: number, max: number): number | null {
  if (!value || !/^\d+$/.test(value)) return null;
  const n = Number(value);
  return n >= min && n <= max ? n : null;
}

/** What Create Trip starts with, from a search in its URL. */
export function prefillFrom(params: URLSearchParams): { query?: string; form: Partial<TripForm> } {
  const form: Partial<TripForm> = {};
  const query = params.get("destination")?.trim().slice(0, MAX_QUERY) || undefined;

  // Both or neither: a start without a usable length would be a guess at the end day.
  const start = isoDay(params.get("start"));
  // Up to the longest any server allows: the form then checks this server's limit.
  const days = whole(params.get("days"), LIMITS.minDays, LIMITS.longestDays);
  if (start && days !== null) form.dates = { from: start, to: addDays(start, days - 1) };

  const travellers = whole(params.get("travellers"), LIMITS.minTravellers, LIMITS.maxTravellers);
  if (travellers !== null) form.travellers = travellers;

  const currency = params.get("currency");
  const known = (CURRENCIES as readonly string[]).includes(currency ?? "") ? (currency as Currency) : null;
  if (known) form.currency = known;
  const budget = params.get("budget")?.trim().slice(0, 20) ?? "";
  const amount = budget ? parseAmount(budget, known ?? EMPTY_FORM.currency) : null;
  if (amount?.minor !== undefined && amount.minor > 0 && amount.minor <= LIMITS.maxBudgetMinor) {
    form.budget = budget;
  }
  return { query, form };
}
