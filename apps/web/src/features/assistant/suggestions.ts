import type { Trip, VersionRead } from "@/lib/api/generated";

/** §14: the assistant is a drawer from the side from tablet up, a full sheet on a phone. */
export const SIDE = "(min-width: 768px)";

/** S10's suggested prompts, from what the trip has (ASST-05): never a question it can't take. */
export function suggestions(trip: Trip, version: VersionRead | null): string[] {
  if (!version) return [`What's worth seeing in ${trip.destination.name}?`, "What will the weather be like?"];
  const first = version.days[0]?.slots[0]?.place.name.value;
  return [
    "What will the weather be like on day 1?",
    first ? `Where can we eat near ${first}?` : "Where can we eat nearby?",
    ...(version.budget ? ["What does the budget cover?"] : []),
    "Can we start later on day 1?",
  ].slice(0, 3);
}
