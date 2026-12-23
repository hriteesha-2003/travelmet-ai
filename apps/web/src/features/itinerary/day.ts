import type { Activity, Day } from "@/lib/api/generated";

/** The day palette (§14): colour-blind safe, one hue per day, with the number shown too. */
export const dayColour = (day: number) => `var(--color-day-${((day - 1) % 7) + 1})`;

export const dayAnchor = (day: number) => `day-${day}`;

export interface Stop {
  activity: Activity;
  /** Set when the leg starts from a stop other than the one shown just before. */
  legFrom: string | null;
}

const SLOT_ORDER: Record<Activity["slot"], number> = { morning: 0, afternoon: 1, evening: 2 };

/**
 * The day's stops by slot, then start time. A leg is "from the previous stop" in
 * the version's own order; if that isn't the stop shown just before, the leg names
 * where it starts, so it is never read as the wrong journey.
 */
export function stopsOf(day: Day): Stop[] {
  const shown = [...day.slots].sort(
    (a, b) => SLOT_ORDER[a.slot] - SLOT_ORDER[b.slot] || a.start.localeCompare(b.start),
  );
  return shown.map((activity, i) => {
    const previous = day.slots[day.slots.indexOf(activity) - 1];
    const adjacent = previous !== undefined && shown[i - 1] === previous;
    return { activity, legFrom: adjacent || !previous ? null : (previous.place.name.value ?? "the previous stop") };
  });
}
