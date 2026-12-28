import { minorDigits } from "@/features/trips/rules";
import type { Money } from "@/lib/api/generated";

/**
 * The user's language for numbers and dates. jsdom reports "en-US" on every
 * machine, so tests and snapshots don't depend on the developer's own locale.
 */
const locale = (): string | undefined => (typeof navigator === "undefined" ? undefined : navigator.language);

/** Minor units → "₹500" or "€12.50": no ".00" on whole amounts. */
export function money(amountMinor: number, currency: string): string {
  const digits = minorDigits(currency);
  const amount = amountMinor / 10 ** digits;
  return new Intl.NumberFormat(locale(), {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
    maximumFractionDigits: Number.isInteger(amount) ? 0 : digits,
  }).format(amount);
}

/** Typical, with the range when it is one: { typical: "₹500", range: "₹400–₹700" }. */
export function moneyRange(value: Money): { typical: string; range: string | null } {
  const typical = money(value.typical_minor, value.currency);
  if (value.low_minor === value.high_minor) return { typical, range: null };
  return { typical, range: `${money(value.low_minor, value.currency)}–${money(value.high_minor, value.currency)}` };
}

/** 180 → "3 h", 90 → "1 h 30 min", 45 → "45 min". */
export function minutes(total: number): string {
  const h = Math.floor(total / 60);
  const m = total % 60;
  if (h === 0) return `${m} min`;
  return m === 0 ? `${h} h` : `${h} h ${m} min`;
}

export function km(value: number): string {
  return `${new Intl.NumberFormat(locale(), { maximumFractionDigits: 1 }).format(value)} km`;
}

/** "2027-02-10" → a Date at local midnight, so formatting never shifts the day. */
function calendarDay(iso: string): Date {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number) as [number, number, number];
  return new Date(y, m - 1, d);
}

/** "Wed, 10 Feb" style, in the user's language. */
export function dayDate(iso: string): string {
  return new Intl.DateTimeFormat(locale(), { weekday: "short", day: "numeric", month: "short" }).format(
    calendarDay(iso),
  );
}

/** "Dec 2026": when a curated value was reviewed. */
export function monthYear(iso: string): string {
  return new Intl.DateTimeFormat(locale(), { month: "short", year: "numeric" }).format(calendarDay(iso));
}

/** "3 Jan 2027": the calendar day of a date or timestamp, as written. */
export function fullDate(iso: string): string {
  return new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short", year: "numeric" }).format(
    calendarDay(iso),
  );
}

export function percent(value: number): string {
  return `${Math.round(value)}%`;
}

/** 2400 → "2,400", in the user's language. */
export function count(value: number): string {
  return new Intl.NumberFormat(locale()).format(value);
}

/** Milliseconds as seconds: 28000 → "28.0 s", 850 → "0.9 s". */
export function seconds(ms: number): string {
  return `${new Intl.NumberFormat(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(ms / 1000)} s`;
}
