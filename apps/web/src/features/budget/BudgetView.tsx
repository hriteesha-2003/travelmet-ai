import { Ban } from "lucide-react";
import type { ReactNode } from "react";

import { useEstimateOwner } from "@/design-system/honest-data/owner";
import { reasonText, sourceLabel, sourceName, type Owner } from "@/design-system/honest-data/source";
import { CompletenessNote } from "@/design-system/honest-data/CompletenessNote";
import { RangeValue } from "@/design-system/honest-data/RangeValue";
import { SourceBadge, SourcePill, UnavailableValue } from "@/design-system/honest-data/SourceBadge";
import type { BudgetLine, Fx, ItineraryBudget, SharedCost, SourceRef, Trip, VersionRead } from "@/lib/api/generated";
import { fullDate, money, percent } from "@/lib/format";
import { cn } from "@/lib/utils";

const CATEGORY: Record<BudgetLine["category"], string> = {
  stay: "Stay",
  food: "Food",
  transport: "Local transport",
  activities: "Sights and activities",
  buffer: "Buffer",
};

const STATUS: Record<SourceRef["status"], string> = {
  verified: "Verified",
  estimated: "Estimated",
  forecast: "Forecast",
  historical: "Historical",
  unavailable: "Unavailable",
};

const plusUnknown = (n: number) => `plus ${n} ${n === 1 ? "item" : "items"} with unknown costs`;

/** "nights × rooms × …": the line's formula, without the "Calculated:" or "Your estimate:"
 * the badge already says. */
const formula = (source: SourceRef) => source.name.replace(/^(Calculated|Your estimate):\s*/, "");

/**
 * An amount in minor units, as the API sent it. `data-minor` lets tests check the
 * page shows the backend's numbers and that the lines add up to the total (T-129).
 */
function Amount({ minor, currency, className }: { minor: number; currency: string; className?: string }) {
  return (
    <span className={cn("tabular", className)} data-minor={minor}>
      {money(minor, currency)}
    </span>
  );
}

/** The utilisation ring (S9): the typical total's share of the trip's budget. */
function UtilisationRing({ used, over, budgetText }: { used: number; over: boolean; budgetText: string }) {
  const r = 52;
  const circumference = 2 * Math.PI * r;
  const shown = Math.min(1, used);
  return (
    <div
      role="meter"
      aria-label="Share of your budget"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(used * 100)}
      aria-valuetext={`${percent(used * 100)} of ${budgetText}`}
      className="relative size-32 shrink-0"
    >
      <svg viewBox="0 0 120 120" aria-hidden="true" className="size-full -rotate-90">
        <circle cx="60" cy="60" r={r} fill="none" strokeWidth="12" className="stroke-tint-200" />
        <circle
          cx="60"
          cy="60"
          r={r}
          fill="none"
          strokeWidth="12"
          strokeLinecap="round"
          strokeDasharray={`${shown * circumference} ${circumference}`}
          className={over ? "stroke-coral-700" : "stroke-moss-600"}
        />
      </svg>
      <div aria-hidden="true" className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="tabular text-h3 text-ink-900">{percent(used * 100)}</span>
        <span className="text-caption text-ink-600">of budget</span>
      </div>
    </div>
  );
}

function Stat({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-caption text-ink-600">{term}</dt>
      <dd className="text-body text-ink-900">{children}</dd>
    </div>
  );
}

/** How the trip currency was reached (S9 "FX rate and date", §8.5). */
function Conversion({ fx, currency, compared = true }: { fx: Fx | null | undefined; currency: string; compared?: boolean }) {
  if (!fx || fx.from === fx.to) {
    return <p className="text-caption text-ink-600">All prices in {currency}; nothing was converted.</p>;
  }
  if (!fx.rate) {
    return (
      <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-caption text-ink-600">
        Prices are in {fx.from}: conversion to {fx.to} is unavailable
        {compared ? ", so they can't be compared with your budget." : "."}
        <SourceBadge source={fx.source} />
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-caption text-ink-600">
      <span>
        Converted from {fx.from} at{" "}
        <span className="tabular text-ink-900">
          1 {fx.from} = {fx.rate} {fx.to}
        </span>
        {fx.rate_date && <>, the rate of {fullDate(fx.rate_date)}</>}
      </span>
      <SourceBadge source={fx.source} />
    </p>
  );
}

/** Where a line's numbers came from: the inputs its formula used (BUD-03). */
function Inputs({ inputs }: { inputs: SourceRef[] }) {
  const owner = useEstimateOwner();
  const unique = inputs.filter((ref, i) => inputs.findIndex((other) => other.name === ref.name) === i);
  if (unique.length === 0) return null;
  // ADR 0078: a web price names the pages it was read from, so the reader can check them.
  const pages = unique
    .filter((ref) => ref.type === "web")
    .flatMap((ref) => ref.inputs ?? [])
    .filter((page, i, all) => page.url && all.findIndex((other) => other.url === page.url) === i);
  return (
    <>
    <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-caption text-ink-600">
      Based on
      {unique.map((ref) => (
        <span key={ref.name} className="inline-flex items-center gap-1">
          {/* A provider's badge already says its name. */}
          {sourceLabel(ref, owner).text !== sourceName(ref, owner) && (
            <span className="text-ink-900">{sourceName(ref, owner)}</span>
          )}
          <SourceBadge source={ref} />
        </span>
      ))}
    </p>
    {pages.length > 0 && (
      <p className="flex flex-wrap gap-x-2 gap-y-1 text-caption text-ink-600">
        Pages:
        {pages.map((page) => (
          <a
            key={page.url}
            href={page.url!}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="text-ink-900 underline underline-offset-4 hover:text-brand-600"
          >
            {page.name}
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        ))}
      </p>
    )}
    </>
  );
}

/** One category bar (S9): amount, share of the total, status, formula and inputs. */
function Line({ line, total }: { line: BudgetLine; total: number }) {
  const { value, source } = line.amount;
  const share = value && total > 0 ? value.typical_minor / total : 0;
  const id = `budget-line-${line.category}`;
  return (
    <li aria-labelledby={id} className="flex flex-col gap-1.5" data-line={line.category}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h4 id={id} className="text-body font-medium text-ink-900">
          {CATEGORY[line.category]}
        </h4>
        <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-small text-ink-900">
          {value ? (
            <>
              <RangeValue value={value} className="font-medium" />
              <span className="text-caption text-ink-600">· {STATUS[source.status]}</span>
              <SourceBadge source={source} />
            </>
          ) : (
            <UnavailableValue source={source} />
          )}
        </p>
      </div>
      {value && (
        <div className="flex items-center gap-3">
          <div aria-hidden="true" className="h-2 flex-1 overflow-hidden rounded-full bg-tint-200">
            <div className="h-full rounded-full bg-brand-600" style={{ width: `${share * 100}%` }} />
          </div>
          <span className="tabular w-10 text-right text-caption text-ink-600">
            <span className="sr-only">Share of the total: </span>
            {percent(share * 100)}
          </span>
        </div>
      )}
      <p className="text-caption text-ink-600">
        {value ? formula(source) : reasonText(source.reason)}
        {line.unknown_items > 0 && value && ` · ${plusUnknown(line.unknown_items)}`}
      </p>
      <Inputs inputs={source.inputs ?? []} />
    </li>
  );
}

const LEGEND: { kind: "calculated" | "estimate" | "user" | "sourced" | "unavailable"; text: string; meaning: string }[] = [
  {
    kind: "calculated",
    text: "Calculated",
    meaning: "Worked out by Travelmet with a fixed formula from the sources listed under it. No AI is involved.",
  },
  {
    kind: "estimate",
    text: "Estimate",
    meaning: "From our cost index for this destination, or from web pages where we have none, with the month it was last checked.",
  },
  {
    kind: "user",
    text: "Your estimate",
    meaning: "A figure you gave for a place we have no prices for, times the days or travellers.",
  },
  { kind: "sourced", text: "Provider", meaning: "From a live service, such as road distances or exchange rates." },
  {
    kind: "unavailable",
    text: "Unavailable",
    meaning: "We have no price. It is left out, never counted as zero, and the note under the total counts it.",
  },
];

const THEIR_ESTIMATE = {
  text: "Traveller's estimate",
  meaning: "A figure the traveller gave for a place we have no prices for, times the days or travellers.",
};

function Legend({ yours, owner = "yours" }: { yours: boolean; owner?: Owner }) {
  return (
    <section aria-labelledby="budget-legend" className="flex flex-col gap-2">
      <h3 id="budget-legend" className="text-small font-medium text-ink-900">
        What the labels mean
      </h3>
      <dl className="flex flex-col gap-2 text-caption text-ink-600">
        {LEGEND.filter((entry) => yours || entry.kind !== "user")
          .map((entry) => (owner === "theirs" && entry.kind === "user" ? { ...entry, ...THEIR_ESTIMATE } : entry))
          .map((entry) => (
          <div key={entry.kind} className="flex flex-wrap items-start gap-x-2 gap-y-1">
            <dt>
              <SourcePill kind={entry.kind} text={entry.text} />
            </dt>
            <dd className="min-w-0 flex-1">{entry.meaning}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Map-only (§8.7): no prices, so no estimate, and nothing guessed in its place. */
function NoEstimate() {
  return (
    <section aria-labelledby="budget-heading" className="flex flex-col gap-3 rounded-card border border-line bg-surface p-6">
      <h2 id="budget-heading" className="flex items-center gap-2 text-h3 text-ink-900">
        <Ban aria-hidden="true" className="size-5 text-ink-600" />
        We can't estimate this trip's cost
      </h2>
      <p className="text-body text-ink-600">
        There is no price data for this destination, so no cost is guessed. Places, routes and weather are still
        planned from real data.
      </p>
    </section>
  );
}

/**
 * S9 Budget (T-129): the typical total with its range, per person, remaining and
 * utilisation (BUD-02, BUD-07), one bar per §8.5 line with its status and source
 * (BUD-01, BUD-03), the completeness note, the conversion rate and a legend.
 * Every number is the version's, calculated in Python: nothing is added up here.
 */
export function BudgetView({ version, trip }: { version: Pick<VersionRead, "budget" | "fx">; trip: Trip }) {
  const budget: ItineraryBudget | null = version.budget;
  if (!budget) return <NoEstimate />;

  const { currency } = budget;
  const over = budget.remaining_minor !== null && budget.remaining_minor < 0;
  const budgetText = money(trip.budget.amount_minor, trip.budget.currency);

  return (
    <section aria-labelledby="budget-heading" className="flex flex-col gap-6">
      <h2 id="budget-heading" className="text-h2 text-ink-900">
        Budget
      </h2>
      <div className="flex flex-col gap-5 rounded-card border border-line bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-6">
          <div className="flex min-w-0 flex-col gap-1">
            <p className="text-caption text-ink-600">Typical total</p>
            <p className="flex flex-wrap items-start gap-x-2 gap-y-1">
              <RangeValue value={budget} size="display" stacked />
              {budget.source && <SourceBadge source={budget.source} />}
            </p>
            <CompletenessNote count={budget.unknown_items} />
          </div>
          {budget.utilisation !== null && (
            <UtilisationRing used={budget.utilisation} over={over} budgetText={budgetText} />
          )}
        </div>

        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          <Stat term="Per person">
            <Amount minor={budget.per_person_minor} currency={currency} />
            <span className="text-caption text-ink-600">
              {" "}
              · {trip.travellers} {trip.travellers === 1 ? "traveller" : "travellers"}
            </span>
          </Stat>
          <Stat term="Your budget">
            <span className="tabular">{budgetText}</span>
          </Stat>
          {budget.remaining_minor === null ? (
            <Stat term="Left">
              <span className="text-small text-ink-600">Can't compare: currency conversion unavailable</span>
            </Stat>
          ) : over ? (
            <Stat term="Over by">
              <Amount minor={-budget.remaining_minor} currency={currency} className="text-coral-700" />
            </Stat>
          ) : (
            <Stat term="Left">
              <Amount minor={budget.remaining_minor} currency={currency} />
            </Stat>
          )}
        </dl>

        <Conversion fx={version.fx} currency={currency} />
      </div>

      <section aria-labelledby="budget-lines" className="flex flex-col gap-4">
        <h3 id="budget-lines" className="text-h3 text-ink-900">
          Where the money goes
        </h3>
        <ul className="flex flex-col gap-5">
          {budget.lines?.map((line) => (
            <Line key={line.category} line={line} total={budget.typical_minor} />
          ))}
        </ul>
      </section>

      <Legend yours={budget.lines?.some((l) => l.amount.source.type === "user_input") ?? false} />
    </section>
  );
}

/**
 * What a shared trip costs (S13, T-408): S9 without the traveller's budget, so no
 * ring and nothing left or over. The total, its range, the lines and their sources
 * are the version's, as in S9.
 */
export function TripCost({
  cost,
  fx,
  travellers,
}: {
  cost: SharedCost | null;
  fx: Fx | null | undefined;
  travellers: number;
}) {
  if (!cost) return <NoEstimate />;
  const { currency } = cost;
  return (
    <section aria-labelledby="budget-heading" className="flex flex-col gap-6">
      <h2 id="budget-heading" className="text-h2 text-ink-900">
        What it costs
      </h2>
      <div className="flex flex-col gap-5 rounded-card border border-line bg-surface p-5">
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-caption text-ink-600">Typical total</p>
          <RangeValue value={cost} size="display" stacked />
          <CompletenessNote count={cost.unknown_items} />
        </div>
        <dl className="grid grid-cols-2 gap-4">
          <Stat term="Per person">
            <Amount minor={cost.per_person_minor} currency={currency} />
            <span className="text-caption text-ink-600">
              {" "}
              · {travellers} {travellers === 1 ? "traveller" : "travellers"}
            </span>
          </Stat>
        </dl>
        <Conversion fx={fx} currency={currency} compared={false} />
      </div>

      <section aria-labelledby="budget-lines" className="flex flex-col gap-4">
        <h3 id="budget-lines" className="text-h3 text-ink-900">
          Where the money goes
        </h3>
        <ul className="flex flex-col gap-5">
          {cost.lines.map((line) => (
            <Line key={line.category} line={line} total={cost.typical_minor} />
          ))}
        </ul>
      </section>

      <Legend yours={cost.lines.some((l) => l.amount.source.type === "user_input")} owner="theirs" />
    </section>
  );
}
