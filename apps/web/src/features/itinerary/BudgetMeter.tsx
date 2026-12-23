import type { ItineraryBudget, Trip } from "@/lib/api/generated";

import { money, percent } from "./format";
import { SourceBadge, Unavailable } from "./SourceBadge";

/**
 * The header's budget meter (S8): the typical total against the trip's budget,
 * with its range and the completeness note (§14). All numbers are the version's,
 * calculated in Python (BUD-01–03); `onDetails` opens the Budget view (T-129).
 */
export function BudgetMeter({
  budget,
  trip,
  onDetails,
}: {
  budget: ItineraryBudget | null;
  trip: Trip;
  onDetails?: () => void;
}) {
  if (!budget) {
    // Map-only (§8.7): no prices for this destination.
    return (
      <div className="text-small text-ink-900">
        <p className="text-caption text-ink-600">Estimated cost</p>
        <Unavailable /> <span className="text-ink-600">· no price data for this destination</span>
      </div>
    );
  }
  const { currency } = budget;
  const used = budget.utilisation;
  // As every other amount on the page, so the header and the Budget view agree.
  const budgetText = money(trip.budget.amount_minor, trip.budget.currency);
  const over = budget.remaining_minor !== null && budget.remaining_minor < 0;
  return (
    <div className="flex min-w-56 flex-col gap-1.5 text-small text-ink-900">
      <p className="text-caption text-ink-600">Estimated cost</p>
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className="tabular text-h3">{money(budget.typical_minor, currency)}</span>
        {budget.low_minor !== budget.high_minor && (
          <span className="tabular text-caption text-ink-600">
            {money(budget.low_minor, currency)}–{money(budget.high_minor, currency)}
          </span>
        )}
        {budget.source && <SourceBadge source={budget.source} />}
      </p>
      {used !== null ? (
        <>
          <div
            role="meter"
            aria-label="Share of your budget"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(used * 100)}
            aria-valuetext={`${percent(used * 100)} of ${budgetText}`}
            className="h-2 overflow-hidden rounded-full bg-sand-200"
          >
            <div
              className={over ? "h-full bg-coral-700" : "h-full bg-moss-600"}
              style={{ width: `${Math.min(100, used * 100)}%` }}
            />
          </div>
          <p className="text-caption text-ink-600">
            <span className="tabular">{percent(used * 100)}</span> of your {budgetText} budget
            {budget.remaining_minor !== null &&
              (over
                ? ` · over by ${money(-budget.remaining_minor, currency)}`
                : ` · ${money(budget.remaining_minor, currency)} left`)}
          </p>
        </>
      ) : (
        <p className="text-caption text-ink-600">Can't compare with your budget: currency conversion unavailable</p>
      )}
      {budget.unknown_items > 0 && (
        <p className="text-caption text-ink-600">
          {budget.unknown_items} {budget.unknown_items === 1 ? "item has" : "items have"} unknown costs
        </p>
      )}
      {onDetails && (
        <button
          type="button"
          onClick={onDetails}
          className="w-fit text-small font-medium text-ink-900 underline underline-offset-4 hover:text-teal-600"
        >
          See the breakdown
        </button>
      )}
    </div>
  );
}
