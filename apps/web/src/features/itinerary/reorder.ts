import type { Day } from "@/lib/api/generated";

/** Where a stop can go: day number, and its index once it is out of its old place. */
export interface Place {
  day: number;
  index: number;
}

/** A stop's current place in the plan, or null if it isn't there. */
export function placeOf(days: Day[], id: string): Place | null {
  for (const day of days) {
    const index = day.slots.findIndex((s) => s.id === id);
    if (index >= 0) return { day: day.day, index };
  }
  return null;
}

/**
 * Every place `id` could be put, in reading order: each day's gaps between the other
 * stops, first to last, day after day. Arrow keys step through this list (T-203).
 */
export function placesFor(days: Day[], id: string): Place[] {
  return days.flatMap((day) => {
    const others = day.slots.filter((s) => s.id !== id).length;
    return Array.from({ length: others + 1 }, (_, index) => ({ day: day.day, index }));
  });
}

/** The place `delta` steps from `from`, kept within the plan. */
export function step(days: Day[], id: string, from: Place, delta: number): Place {
  const all = placesFor(days, id);
  const at = all.findIndex((p) => p.day === from.day && p.index === from.index);
  return all[Math.min(Math.max(at + delta, 0), all.length - 1)]!;
}

/** How many places a day has for `id`: its other stops, plus one. */
export function placesInDay(days: Day[], id: string, day: number): number {
  const found = days.find((d) => d.day === day);
  return found ? found.slots.filter((s) => s.id !== id).length + 1 : 0;
}

export const samePlace = (a: Place, b: Place) => a.day === b.day && a.index === b.index;

/** "Day 2, position 1 of 3": what the screen reader hears, and what the card shows. */
export function describePlace(days: Day[], id: string, place: Place): string {
  return `Day ${place.day}, position ${place.index + 1} of ${placesInDay(days, id, place.day)}`;
}
