import { differenceInCalendarDays, format } from "date-fns";
import type { DateRange } from "react-day-picker";

import { ApiError } from "@/lib/api/client";
import type { CostAssumptions, DestinationSuggestion, Trip, TripCreate, TripUpdate } from "@/lib/api/generated";

import {
  type Currency,
  type FieldErrors,
  type Interest,
  type Pace,
  type StayTier,
  type Style,
  type Transport,
  type TripField,
  LIMITS,
  minorDigits,
  parseAmount,
  validateTrip,
} from "./rules";

/** What the Create Trip form holds (S5). Converted to the API body by `toRequest`. */
export type TripForm = {
  destination: DestinationSuggestion | null;
  origin: string;
  dates: DateRange | undefined;
  travellers: number;
  budget: string; // as typed, in major units
  currency: Currency;
  style: Style | null;
  interests: Interest[];
  pace: Pace;
  stayTier: StayTier;
  transport: Transport;
  notes: string;
  /** TRIP-09 (T-214): the traveller's own figures, as typed in major units, for a
   * place we have no prices for. Sent only when the place isn't Curated. */
  costs: OwnCosts;
};

export type OwnCosts = { stay: string; food: string; transport: string };
const NO_COSTS: OwnCosts = { stay: "", food: "", transport: "" };
const COST_KEY = {
  stay: "stay_per_night_minor",
  food: "food_per_person_day_minor",
  transport: "transport_per_day_minor",
} as const satisfies Record<keyof OwnCosts, keyof CostAssumptions>;

/** Places whose budget can come from the traveller's own figures: no cost index. */
export function takesOwnCosts(destination: DestinationSuggestion | null): boolean {
  const tier = destination?.coverage.tier;
  return tier === "map_only" || tier === "unchecked";
}

/** The typed figures → the API's, with the first one that isn't a number. Blank ones
 * are left out; all blank is no estimates at all. */
export function ownCosts(costs: OwnCosts, currency: Currency): { value: CostAssumptions | null; error?: string } {
  const value: CostAssumptions = {};
  for (const key of Object.keys(COST_KEY) as (keyof OwnCosts)[]) {
    if (!costs[key].trim()) continue;
    const parsed = parseAmount(costs[key], currency);
    if (parsed.minor === undefined) return { value: null, error: parsed.error };
    value[COST_KEY[key]] = parsed.minor;
  }
  return { value: Object.keys(value).length ? value : null };
}

/**
 * Starting values. The currency defaults to INR: S5 says Curated destinations default to
 * their own currency, which arrives with the curated datasets (T-116).
 */
export const EMPTY_FORM: TripForm = {
  destination: null,
  origin: "",
  dates: undefined,
  travellers: 2,
  budget: "",
  currency: "INR",
  style: null,
  interests: [],
  pace: "balanced",
  stayTier: "mid_range",
  transport: "mixed",
  notes: "",
  costs: NO_COSTS,
};

/** "2026-12-17" → a local Date for the calendar. */
export function localDate(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number) as [number, number, number];
  return new Date(y, m - 1, d);
}

/** The number of days a picked range covers; a single picked day is a 1-day trip. */
export function tripDays(dates: DateRange | undefined): number | undefined {
  if (!dates?.from) return undefined;
  return differenceInCalendarDays(dates.to ?? dates.from, dates.from) + 1;
}

/** Form → API body, plus every rule that body breaks (the same rules the API applies). */
export function toRequest(
  form: TripForm,
  now: Date,
  ownCostsShown = takesOwnCosts(form.destination), // the checked tier's, on the page
  maxDays: number = LIMITS.maxDays, // the server's (T-215)
): { body: TripCreate; errors: FieldErrors } {
  const amount = parseAmount(form.budget, form.currency);
  const body = {
    destination: form.destination ?? undefined,
    origin: form.origin.trim() || null,
    start_date: form.dates?.from ? format(form.dates.from, "yyyy-MM-dd") : undefined,
    days: tripDays(form.dates),
    travellers: form.travellers,
    budget: { amount_minor: amount.minor ?? Number.NaN, currency: form.currency },
    style: form.style ?? undefined,
    interests: form.interests,
    pace: form.pace,
    stay_tier: form.stayTier,
    transport: form.transport,
    notes: form.notes.trim() || null,
  };
  const own = ownCostsShown ? ownCosts(form.costs, form.currency) : { value: null };
  const errors = validateTrip(body, now, maxDays);
  if (amount.error) errors.budget = amount.error;
  if (own.error) errors.cost_assumptions = own.error;
  if (own.value) Object.assign(body, { cost_assumptions: own.value });
  return { body: body as TripCreate, errors };
}

/** The API's 422 field errors, keyed like the client's (TRIP-02: field-level errors). */
export function serverFieldErrors(error: unknown): FieldErrors | null {
  if (!(error instanceof ApiError) || error.code !== "validation_error") return null;
  const fields = (error.details.fields ?? []) as { loc?: string[]; msg?: string }[];
  const errors: FieldErrors = {};
  for (const f of fields) {
    const [where, field] = f.loc ?? [];
    if (where === "body" && field && f.msg) errors[field as TripField] ??= f.msg;
  }
  return Object.keys(errors).length ? errors : null;
}

/** The form control each API field's error is shown beside. */
export type FormControl = "destination" | "origin" | "dates" | "travellers" | "budget" | "costs" | "style" | "interests" | "pace" | "stayTier" | "transport" | "notes";

const CONTROL: Record<TripField, FormControl> = {
  destination: "destination",
  origin: "origin",
  start_date: "dates",
  days: "dates",
  travellers: "travellers",
  budget: "budget",
  style: "style",
  interests: "interests",
  pace: "pace",
  stay_tier: "stayTier",
  transport: "transport",
  notes: "notes",
  cost_assumptions: "costs",
};

/** Form order, so the first error gets focus. */
export const CONTROL_ORDER: FormControl[] = [
  "destination",
  "origin",
  "dates",
  "travellers",
  "budget",
  "costs",
  "style",
  "interests",
  "pace",
  "stayTier",
  "transport",
  "notes",
];

export function byControl(errors: FieldErrors): Partial<Record<FormControl, string>> {
  const out: Partial<Record<FormControl, string>> = {};
  // start_date before days, so "Choose your travel dates." wins over the day count.
  for (const field of Object.keys(CONTROL) as TripField[]) {
    const message = errors[field];
    if (message) out[CONTROL[field]] ??= message;
  }
  return out;
}

// --- how each choice is shown ----------------------------------------------------------

export const STYLE_LABEL: Record<Style, string> = {
  cultural: "Cultural",
  foodie: "Foodie",
  outdoors: "Outdoors",
  budget: "Budget",
  family: "Family",
};

export const INTEREST_LABEL: Record<Interest, string> = {
  history: "History",
  culture: "Culture",
  art: "Art",
  food: "Food",
  nature: "Nature",
  shopping: "Shopping",
  photography: "Photography",
  nightlife: "Nightlife",
};

export const PACE_LABEL: Record<Pace, { title: string; description: string }> = {
  relaxed: { title: "Relaxed", description: "2–3 stops a day" },
  balanced: { title: "Balanced", description: "3–4 stops a day" },
  packed: { title: "Packed", description: "5 or more stops a day" },
};

export const STAY_LABEL: Record<StayTier, { title: string; description: string }> = {
  budget: { title: "Budget", description: "Hostels and simple guesthouses" },
  mid_range: { title: "Mid-range", description: "Comfortable hotels" },
  premium: { title: "Premium", description: "Upscale hotels" },
};

export const TRANSPORT_LABEL: Record<Transport, string> = {
  walking: "Walking",
  public_transit: "Public transit",
  taxi: "Taxi or auto",
  mixed: "A mix",
};

/** "₹25,000" in the user's locale; falls back to the raw text while it's being typed. */
export function formatMoney(text: string, currency: Currency): string | null {
  const amount = parseAmount(text, currency);
  if (amount.minor === undefined) return null;
  const digits = minorDigits(currency);
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
    maximumFractionDigits: digits,
  }).format(amount.minor / 10 ** digits);
}

/** A saved trip's destination as the destination picker holds a search result (T-210). */
export function placeOf(trip: Trip): DestinationSuggestion {
  const d = trip.destination;
  return {
    name: d.name,
    region: d.region,
    country: d.country,
    country_code: d.country_code,
    lat: d.lat,
    lon: d.lon,
    osm_id: d.osm_id,
    kind: null,
    source: d.source,
    time_zone: { value: d.tz, source: { type: "derived", name: "Saved with the trip", status: "verified" } },
    coverage: { tier: d.tier, curated_slug: d.slug },
  };
}

/** The form for editing a saved trip: its own values (TRIP-05, T-210). */
export function formFromTrip(trip: Trip): TripForm {
  const digits = minorDigits(trip.budget.currency);
  return {
    destination: placeOf(trip),
    origin: trip.origin ?? "",
    dates: { from: localDate(trip.start_date), to: localDate(trip.end_date) },
    travellers: trip.travellers,
    budget: String(trip.budget.amount_minor / 10 ** digits),
    currency: trip.budget.currency as Currency,
    style: trip.style,
    interests: trip.interests,
    pace: trip.pace,
    stayTier: trip.stay_tier,
    transport: trip.transport,
    notes: trip.notes ?? "",
    costs: costsFromTrip(trip),
  };
}

function costsFromTrip(trip: Trip): OwnCosts {
  const given = trip.cost_assumptions;
  if (!given) return NO_COSTS;
  const digits = minorDigits(trip.budget.currency);
  const text = (minor: number | null | undefined) => (minor == null ? "" : String(minor / 10 ** digits));
  return {
    stay: text(given.stay_per_night_minor),
    food: text(given.food_per_person_day_minor),
    transport: text(given.transport_per_day_minor),
  };
}

/** A PATCH body: the form's values, without the destination when it is the saved one,
 * so its time zone and coverage stay as they were worked out. */
export function editBody(body: TripCreate, trip: Trip): TripUpdate {
  const d = trip.destination;
  const same = body.destination.lat === d.lat && body.destination.lon === d.lon && body.destination.name === d.name;
  const { destination, ...rest }: TripUpdate = body;
  // T-214: estimates the traveller cleared, or a place that is now priced, send null.
  if (!rest.cost_assumptions && trip.cost_assumptions) rest.cost_assumptions = null;
  return same ? rest : { ...rest, destination };
}
