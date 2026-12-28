import { format } from "date-fns";

import { CoverageBadge } from "@/design-system/honest-data/CoverageBadge";
import { COVERAGE, WEB_PRICES_MEANING } from "@/design-system/honest-data/coverage";
import { placeLabel } from "@/features/destinations/place-label";

import {
  INTEREST_LABEL,
  PACE_LABEL,
  STAY_LABEL,
  STYLE_LABEL,
  TRANSPORT_LABEL,
  type TripForm,
  formatMoney,
  tripDays,
} from "./trip-form";

const NOT_SET = "Not chosen yet";

function datesText(form: TripForm): string {
  const from = form.dates?.from;
  if (!from) return NOT_SET;
  const days = tripDays(form.dates) ?? 1;
  const to = form.dates?.to ?? from;
  const range =
    days === 1
      ? format(from, "d MMM yyyy")
      : `${format(from, "d MMM")} – ${format(to, "d MMM yyyy")}`;
  return `${range} · ${days} ${days === 1 ? "day" : "days"}`;
}

/**
 * S5's live summary: repeats every input and the coverage tier before submit (TRIP-08).
 * Used in the sticky side card (desktop) and the bottom sheet (mobile).
 */
export function TripSummary({
  form,
  checkingCoverage = false,
}: {
  form: TripForm;
  checkingCoverage?: boolean;
}) {
  const rows: [string, string][] = [
    ["Dates", datesText(form)],
    [
      "Travellers",
      `${form.travellers} ${form.travellers === 1 ? "traveller" : "travellers"}`,
    ],
    ["Budget", formatMoney(form.budget, form.currency) ?? NOT_SET],
    ["Style", form.style ? STYLE_LABEL[form.style] : NOT_SET],
    [
      "Interests",
      form.interests.length
        ? form.interests.map((i) => INTEREST_LABEL[i]).join(", ")
        : NOT_SET,
    ],
    ["Pace", PACE_LABEL[form.pace].title],
    ["Stay", STAY_LABEL[form.stayTier].title],
    ["Getting around", TRANSPORT_LABEL[form.transport]],
  ];
  if (form.origin.trim()) rows.unshift(["From", form.origin.trim()]);
  const tier = form.destination?.coverage.tier;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <p className="text-small text-ink-600">Destination</p>
        <p className="font-display text-h3 text-ink-900">
          {form.destination ? placeLabel(form.destination) : NOT_SET}
        </p>
        {checkingCoverage && (
          <p className="mt-2 text-small text-ink-600">Checking map coverage…</p>
        )}
        {tier && !checkingCoverage && (
          <div className="mt-2 flex flex-col gap-1 text-small text-ink-600">
            <CoverageBadge tier={tier} />
            <span>{form.destination?.coverage.web_prices ? WEB_PRICES_MEANING : COVERAGE[tier].meaning}</span>
          </div>
        )}
      </div>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-small">
        {rows.map(([term, detail]) => (
          <div key={term} className="contents">
            <dt className="text-ink-600">{term}</dt>
            <dd
              className={
                detail === NOT_SET ? "text-ink-600" : "tabular text-ink-900"
              }
            >
              {detail}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
