// Saved preferences (T-105, T-106, PREF-01 to PREF-04): the API calls, how each choice
// is shown, and what a new trip starts with.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { minorDigits, type Currency } from "@/features/trips/rules";
import type { TripForm } from "@/features/trips/trip-form";
import { apiFetch } from "@/lib/api/client";
import type { Preferences, PreferencesRead } from "@/lib/api/generated";

export type BudgetBand = NonNullable<Preferences["budget_band"]>;
export type AccessFlag = NonNullable<Preferences["access_flags"]>[number];
export type PreferenceField = keyof Preferences;

export const BUDGET_BANDS = ["tight", "moderate", "generous"] as const satisfies readonly BudgetBand[];
export const ACCESS_FLAGS = ["step_free", "limited_walking"] as const satisfies readonly AccessFlag[];

/** §19.1, the same multiples the evaluation uses, as fractions so the sums stay exact. */
// The multiples, for words only: the API works out each band's amount (T-106).
export const BAND_MULTIPLE: Record<BudgetBand, string> = { tight: "1.05", moderate: "1.3", generous: "2" };

export const BAND_LABEL: Record<BudgetBand, { title: string; description: string }> = {
  tight: { title: "Tight", description: "Close to the cheapest plan" },
  moderate: { title: "Moderate", description: "Some room to spare" },
  generous: { title: "Generous", description: "Plenty of room" },
};

export const ACCESS_LABEL: Record<AccessFlag, string> = {
  step_free: "Step-free access",
  limited_walking: "Limited walking",
};

/** Everything empty: what skipping every question saves. */
export const NO_PREFERENCES: Required<Preferences> = {
  styles: [],
  interests: [],
  budget_band: null,
  stay_tier: null,
  transport: null,
  pace: null,
  access_flags: [],
};

export const PREFERENCES_KEY = ["preferences"] as const;

export function usePreferences(enabled = true) {
  return useQuery({
    queryKey: PREFERENCES_KEY,
    queryFn: () => apiFetch<PreferencesRead>("/users/me/preferences"),
    enabled,
    staleTime: 5 * 60_000,
    // Optional: if they can't be read, the trip form starts from its own defaults at once.
    retry: false,
  });
}

export function useSavePreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Required<Preferences>) =>
      apiFetch<PreferencesRead>("/users/me/preferences", { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: (saved) => queryClient.setQueryData(PREFERENCES_KEY, saved),
  });
}

/**
 * Every field present, as the editor holds them and `PUT` takes them: only the
 * preference fields, so a read's `saved_at` is never sent back (the API refuses it).
 */
export function complete(saved: Preferences | undefined): Required<Preferences> {
  const fields = Object.keys(NO_PREFERENCES) as (keyof Preferences)[];
  return Object.fromEntries(fields.map((f) => [f, saved?.[f] ?? NO_PREFERENCES[f]])) as Required<Preferences>;
}

/**
 * PREF-03: what a new trip starts with. Only what was saved; anything else keeps the
 * form's own default. A trip has one style, so it takes the first saved one.
 */
export function formFromPreferences(saved: Preferences | undefined): Partial<TripForm> {
  if (!saved) return {};
  const form: Partial<TripForm> = {};
  const [style] = saved.styles ?? [];
  if (style) form.style = style;
  if (saved.interests?.length) form.interests = [...saved.interests];
  if (saved.pace) form.pace = saved.pace;
  if (saved.stay_tier) form.stayTier = saved.stay_tier;
  if (saved.transport) form.transport = saved.transport;
  return form;
}

/** Minor units as the budget field shows them: "12400", or "12400.50". */
export function amountText(minor: number, currency: Currency): string {
  const digits = minorDigits(currency);
  const major = minor / 10 ** digits;
  return Number.isInteger(major) ? String(major) : major.toFixed(digits);
}
