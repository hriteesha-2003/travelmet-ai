import { useId } from "react";

import { SourceBadge } from "@/design-system/honest-data/SourceBadge";
import { IssueCallout } from "@/design-system/honest-data/IssueCallout";
import type { Activity, Day, Issue } from "@/lib/api/generated";
import { dayDate } from "@/lib/format";

import { ActivityCard } from "./ActivityCard";
import { useEditing } from "./editing";
import { MovingStop } from "./MovingStop";
import { RegenerateDay } from "./RegenerateDay";
import { DayDropZone } from "./Reorder";
import { useSortableCard } from "./useSortableCard";
import { dayAnchor, dayColour, stopsOf, type Stop } from "./day";
import { TravelLeg } from "./TravelLeg";
import { WeatherStrip } from "./WeatherStrip";

const SLOTS: { slot: Activity["slot"]; label: string }[] = [
  { slot: "morning", label: "Morning" },
  { slot: "afternoon", label: "Afternoon" },
  { slot: "evening", label: "Evening" },
];

/** A card that can be dragged, or moved from the keyboard, to another place (T-203). */
function SortableActivity({ activity }: { activity: Activity }) {
  return <ActivityCard activity={activity} sortable={useSortableCard(activity)} />;
}

/** Morning, Afternoon or Evening (ITIN-01), with the leg into each stop above it. */
function TimeSlotGroup({ label, stops }: { label: string; stops: Stop[] }) {
  const editing = useEditing();
  // A group, not a region: a landmark per slot per day would repeat "Morning" across
  // the page's landmark list (axe landmark-unique, T-406).
  const headingId = useId();
  return (
    <div role="group" aria-labelledby={headingId} className="flex flex-col">
      <h3 id={headingId} className="mb-2 text-caption font-medium tracking-wide text-ink-600 uppercase">
        {label}
      </h3>
      {stops.length === 0 ? (
        <p className="text-small text-ink-600">Nothing planned</p>
      ) : (
        <div className="flex flex-col">
          {stops.map(({ activity, legFrom }) => (
            <MovingStop key={activity.id}>
              {activity.leg_from_previous && <TravelLeg leg={activity.leg_from_previous} from={legFrom} />}
              {editing ? <SortableActivity activity={activity} /> : <ActivityCard activity={activity} />}
            </MovingStop>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * One day of the itinerary (S8 DaySection): header, what the checks found about the
 * day (§14 issue callouts), weather, notes and its three slots.
 */
export function DaySection({ day, issues = [] }: { day: Day; issues?: Issue[] }) {
  const stops = stopsOf(day);
  const editing = useEditing();
  const slots = SLOTS.map(({ slot, label }) => (
    <TimeSlotGroup key={slot} label={label} stops={stops.filter((s) => s.activity.slot === slot)} />
  ));
  const headingId = `${dayAnchor(day.day)}-heading`;
  return (
    <section id={dayAnchor(day.day)} aria-labelledby={headingId} className="scroll-mt-20 flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <h2 id={headingId} className="flex items-center gap-2 text-h2 text-ink-900">
          <span
            aria-hidden="true"
            className="size-4 rounded-full shadow-md ring-4 ring-surface"
            style={{ backgroundColor: dayColour(day.day) }}
          />
          Day {day.day}
          <span className="text-body font-normal text-ink-600">· {dayDate(day.date)}</span>
        </h2>
        {day.title.value && (
          <p className="flex flex-wrap items-center gap-2 text-body text-ink-900">
            {day.title.value}
            <SourceBadge source={day.title.source} />
          </p>
        )}
      </header>

      {issues.length > 0 && (
        <ul aria-label={`Checks on day ${day.day}`} className="flex flex-col gap-2">
          {issues.map((issue, i) => (
            <li key={i}>
              {/* The day is this section's own heading. */}
              <IssueCallout issue={issue} showDay={false} />
            </li>
          ))}
        </ul>
      )}

      {editing && <RegenerateDay tripId={editing.tripId} day={day} />}

      <WeatherStrip weather={day.weather} />

      {day.notes && day.notes.length > 0 && (
        <ul aria-label={`Notes for day ${day.day}`} className="flex flex-col gap-1 text-small text-ink-900">
          {day.notes.map((note, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2">
              {note.value}
              <SourceBadge source={note.source} />
            </li>
          ))}
        </ul>
      )}

      {editing ? <DayDropZone day={day}>{slots}</DayDropZone> : slots}
    </section>
  );
}
