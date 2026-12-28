import { Button } from "@/design-system/primitives/button";
import { SourceBadge } from "@/design-system/honest-data/SourceBadge";
import { amountText, BAND_LABEL, BAND_MULTIPLE, type BudgetBand } from "@/features/preferences/preferences";
import { money } from "@/lib/format";

import { useCheapestPlan } from "./cheapest-plan";
import type { Currency } from "./rules";
import { STAY_LABEL, type TripForm } from "./trip-form";
import { tripDays } from "./trip-form";

/**
 * PREF-03, T-106: the saved budget band as an amount for this trip. Only for curated
 * destinations, the only ones with prices: the API works out the band × the cheapest
 * plan at the chosen stay tier from the destination's cost index; the browser only
 * shows it. A suggestion the user can take; the budget is never filled in without them.
 */
export function BudgetSuggestion({
  band,
  form,
  onUse,
}: {
  band: BudgetBand | null | undefined;
  form: TripForm;
  onUse: (budget: string, currency: Currency) => void;
}) {
  const slug = form.destination?.coverage.tier === "curated" ? form.destination.coverage.curated_slug : null;
  const days = tripDays(form.dates);
  const plan = useCheapestPlan(
    band && slug && days ? { slug, days, travellers: form.travellers, stayTier: form.stayTier } : null,
  );
  if (!band || !plan.data) return null;

  const { amount_minor: cheapest, by_band, currency } = plan.data;
  const suggested = by_band[band];
  const name = form.destination?.name ?? "this place";
  const label = BAND_LABEL[band].title.toLowerCase();
  if (cheapest.value == null || suggested.value == null) {
    return (
      <p className="text-small text-ink-600">
        Your saved budget is {label}, but {name} has no {STAY_LABEL[form.stayTier].title.toLowerCase()} prices to
        suggest an amount from. <SourceBadge source={cheapest.source} />
      </p>
    );
  }
  const amount = suggested.value;
  const shown = money(amount, currency);
  return (
    <div className="flex flex-col gap-2 rounded-md border border-line bg-paper px-3 py-2.5 sm:flex-row sm:items-center">
      <p className="min-w-0 flex-1 text-small text-ink-900">
        Your saved budget is {label}: about <strong className="tabular">{shown}</strong>, which is{" "}
        {BAND_MULTIPLE[band]} × the cheapest plan here ({money(cheapest.value, currency)} for stays and food).{" "}
        <SourceBadge source={suggested.source} />
      </p>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        onClick={() => onUse(amountText(amount, currency), currency)}
      >
        Use {shown}
      </Button>
    </div>
  );
}
