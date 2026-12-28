import { Clock, MapPin, NotebookPen, Pencil, Pin, Wallet } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { toast } from "@/design-system/primitives/toast";

import { RangeValue } from "@/design-system/honest-data/RangeValue";
import { FactValue, SourceBadge } from "@/design-system/honest-data/SourceBadge";
import { FeedbackThumbs } from "@/features/feedback/FeedbackThumbs";
import { useRatingScope } from "@/features/feedback/feedback";
import type { Activity } from "@/lib/api/generated";
import { minutes } from "@/lib/format";

import { ActivityEditor } from "./ActivityEditor";
import { useEditing } from "./editing";
import type { SortableParts } from "./useSortableCard";
import { ExternalLink } from "./ExternalLink";
import { PlaceAbout } from "./PlaceAbout";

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
    <span className="inline-flex h-6 items-center rounded-full bg-tint-200 px-2.5 text-caption text-ink-900">
      Because you like {INTEREST[tag]}
    </span>
  );
}

/**
 * One stop (ITIN-01): time, duration, cost, location and "why", each with its
 * source. Every value comes from the version; nothing is filled in here.
 */
export function ActivityCard({ activity, sortable }: { activity: Activity; sortable?: SortableParts }) {
  const { place, why } = activity;
  const editing = useEditing();
  const rating = useRatingScope();
  const [open, setOpen] = useState(false);
  const editButton = useRef<HTMLButtonElement>(null);
  const refocus = useRef(false);
  // Back to "Edit stop" once it is shown again. After a remove the card is gone.
  useEffect(() => {
    if (!open && refocus.current) {
      refocus.current = false;
      editButton.current?.focus();
    }
  }, [open]);
  const done = (message: string) => {
    refocus.current = true;
    setOpen(false);
    if (message) toast.success(message);
  };
  return (
    <article
      aria-labelledby={`${activity.id}-name`}
      ref={sortable?.ref}
      style={sortable?.style}
      data-activity={activity.id}
      // Focusable from code only: a marker click on the map moves focus here (T-128).
      tabIndex={-1}
      className="lift flex scroll-mt-24 flex-col gap-3 rounded-card border border-line bg-surface p-5 shadow-sm outline-none focus:ring-2 focus:ring-ring"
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
        {sortable?.handle}
      </div>
      {sortable?.moving && (
        // The live region says the same; this is for whoever is looking.
        <p aria-hidden="true" className="rounded-input bg-tint-200 px-3 py-1.5 text-small text-ink-900">
          Moving to {sortable.moving}. Space to drop, Escape to cancel.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <MapPin aria-hidden="true" className="size-4 shrink-0 text-ink-600" />
        <h4 id={`${activity.id}-name`} className="text-h3 text-ink-900">
          {place.name.value ?? "Unnamed place"}
        </h4>
        <SourceBadge source={place.name.source} />
      </div>

      <PlaceAbout activity={activity} />

      <div className="flex items-center gap-2 text-small text-ink-900">
        <Wallet aria-hidden="true" className="size-3.5 shrink-0 text-ink-600" />
        <span className="sr-only">Cost per person: </span>
        <FactValue fact={activity.cost}>
          {(value) => (
            <span className="inline-flex flex-wrap items-baseline gap-x-1.5">
              <RangeValue value={value} />
              <span className="text-caption text-ink-600">per person</span>
            </span>
          )}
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

      {activity.note && (
        <p className="flex items-start gap-1.5 text-small text-ink-900">
          <NotebookPen aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-ink-600" />
          <span>
            <span className="font-medium">Your note: </span>
            {activity.note}
          </span>
        </p>
      )}

      {activity.links && activity.links.length > 0 && (
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {activity.links.map((link) => (
            <li key={link.url}>
              <ExternalLink href={link.url} label={link.label} />
            </li>
          ))}
        </ul>
      )}

      {editing && open ? (
        <ActivityEditor activity={activity} editing={editing} onDone={done} />
      ) : (
        (editing || rating) && (
          <div className="flex flex-wrap items-start justify-between gap-3">
            {editing && (
              <Button
                ref={editButton}
                type="button"
                size="sm"
                variant="secondary"
                aria-label={`Edit ${place.name.value ?? "this stop"}`}
                onClick={() => setOpen(true)}
              >
                <Pencil aria-hidden="true" />
                Edit stop
              </Button>
            )}
            {rating && (
              <FeedbackThumbs
                tripId={rating.tripId}
                target={{ type: "activity", id: activity.id, version_id: rating.versionId }}
                subject={place.name.value ?? "this stop"}
                className="ml-auto items-end"
              />
            )}
          </div>
        )
      )}
    </article>
  );
}
