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

// Day colours as Tailwind classes, written out so Tailwind finds them in the source.
// Leaflet's SVG paths and marker HTML can't use CSS variables in attributes.
const STROKE = ["stroke-day-1", "stroke-day-2", "stroke-day-3", "stroke-day-4", "stroke-day-5", "stroke-day-6", "stroke-day-7"];
const BORDER = ["border-day-1", "border-day-2", "border-day-3", "border-day-4", "border-day-5", "border-day-6", "border-day-7"];

export const dayStroke = (day: number) => STROKE[(day - 1) % 7]!;
export const dayBorder = (day: number) => BORDER[(day - 1) % 7]!;
