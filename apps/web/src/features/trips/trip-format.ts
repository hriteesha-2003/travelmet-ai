import type { Trip } from "@/lib/api/generated";

import { minorDigits } from "./rules";

/** "2027-01-12" → a Date at local midnight, so formatting never shifts the day. */
function day(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number) as [number, number, number];
  return new Date(y, m - 1, d);
}

export function tripDates(trip: Pick<Trip, "start_date" | "end_date">): string {
  const from = day(trip.start_date);
  const to = day(trip.end_date);
  const sameYear = from.getFullYear() === to.getFullYear();
  const short = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
  const long = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" });
  return trip.start_date === trip.end_date ? long.format(from) : `${short.format(from)} – ${long.format(to)}`;
}

export function tripBudget(trip: Pick<Trip, "budget">): string {
  const { amount_minor, currency } = trip.budget;
  const digits = minorDigits(currency);
  return new Intl.NumberFormat(undefined, { style: "currency", currency, maximumFractionDigits: digits }).format(
    amount_minor / 10 ** digits,
  );
}
