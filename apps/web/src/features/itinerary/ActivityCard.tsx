import { Clock, MapPin, Pin, Wallet } from "lucide-react";

import type { Activity } from "@/lib/api/generated";

import { ExternalLink } from "./ExternalLink";
import { minutes, moneyRange } from "./format";
import { FactValue, SourceBadge } from "./SourceBadge";

const INTEREST: Record<Activity["why"]["tag"], string> = {
  history: "history",
  culture: "culture",
  art: "art",
  food: "food",
  nature: "nature",
  shopping: "shopping",
  photography: "photography",
  nightlife: "nightlife",
};

/** "Because you like history": the trip interest this stop serves. */
export function WhyChip({ tag }: { tag: Activity["why"]["tag"] }) {
  return (
    <span className="inline-flex h-6 items-center rounded-full bg-sand-200 px-2.5 text-caption text-ink-900">
      Because you like {INTEREST[tag]}
    </span>
  );
}

/**
 * One stop (ITIN-01): time, duration, cost, location and "why", each with its
 * source. Every value comes from the version; nothing is filled in here.
 */
export function ActivityCard({ activity }: { activity: Activity }) {
  const { place, why } = activity;
  return (
    <article
      aria-labelledby={`${activity.id}-name`}
      data-activity={activity.id}
      // Focusable from code only: a marker click on the map moves focus here (T-128).
      tabIndex={-1}
      className="flex scroll-mt-24 flex-col gap-3 rounded-card border border-line bg-surface p-4 shadow-sm outline-none focus:ring-2 focus:ring-ring"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-small text-ink-900">
        <span className="tabular font-medium">
          <span className="sr-only">Starts at </span>
          {activity.start}
        </span>
        <FactValue fact={activity.duration_min}>
          {(value) => (
            <span className="inline-flex items-center gap-1">
              <Clock aria-hidden="true" className="size-3.5 text-ink-600" />
              <span className="sr-only">Duration </span>
              <span className="tabular">{minutes(value)}</span>
            </span>
          )}
        </FactValue>
        {activity.pinned && (
          <span className="inline-flex items-center gap-1 text-caption text-ink-600">
            <Pin aria-hidden="true" className="size-3.5" />
            Pinned
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <MapPin aria-hidden="true" className="size-4 shrink-0 text-ink-600" />
        <h4 id={`${activity.id}-name`} className="text-h3 text-ink-900">
          {place.name.value ?? "Unnamed place"}
        </h4>
        <SourceBadge source={place.name.source} />
      </div>

      <div className="flex items-center gap-2 text-small text-ink-900">
        <Wallet aria-hidden="true" className="size-3.5 shrink-0 text-ink-600" />
        <span className="sr-only">Cost per person: </span>
        <FactValue fact={activity.cost}>
          {(value) => {
            const { typical, range } = moneyRange(value);
            return (
              <span>
                <span className="tabular">{typical}</span>
                {range && <span className="tabular text-caption text-ink-600"> ({range})</span>}
                <span className="text-caption text-ink-600"> per person</span>
              </span>
            );
          }}
        </FactValue>
      </div>

      <div className="flex flex-col gap-1.5">
        <WhyChip tag={why.tag} />
        {why.value && (
          <p className="flex flex-wrap items-center gap-1.5 text-small text-ink-900">
            {why.value}
            <SourceBadge source={why.source} />
          </p>
        )}
      </div>

      {activity.links && activity.links.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {activity.links.map((link) => (
            <li key={link.url}>
              <ExternalLink href={link.url} label={link.label} />
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
