import { useQuery } from "@tanstack/react-query";
import { MapPin, Wallet } from "lucide-react";
import { useState } from "react";

import { RangeValue } from "@/design-system/honest-data/RangeValue";
import { FactValue, SourceBadge } from "@/design-system/honest-data/SourceBadge";
import { Button } from "@/design-system/primitives/button";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { problemFrom } from "@/features/auth/form-errors";
import { apiFetch } from "@/lib/api/client";
import type { Activity, CandidateList } from "@/lib/api/generated";
import { km } from "@/lib/format";

import type { Editing } from "./editing";

const EMPTY: Record<string, string> = {
  no_candidates_kept: "This plan was made before other places were kept. Plan the trip again to get some.",
  none_left: "Every nearby place of this kind is already in your plan.",
};

/**
 * T-204 (ITIN-05): up to 3 places near the stop, of the same kind, from the places
 * the planner found for this trip. Choosing one replaces the stop. The API checks it
 * is one of them and works out the budget again.
 */
export function ReplacePicker({
  activity,
  editing,
  onDone,
}: {
  activity: Activity;
  editing: Editing;
  onDone: (message: string) => void;
}) {
  const [error, setError] = useState<string | undefined>();
  const near = useQuery({
    queryKey: ["candidates", editing.tripId, activity.id],
    queryFn: ({ signal }) =>
      apiFetch<CandidateList>(`/trips/${editing.tripId}/candidates?near=${encodeURIComponent(activity.id)}`, {
        signal,
      }),
    retry: false,
  });
  const name = activity.place.name.value ?? "this stop";

  async function choose(placeId: string, choice: string) {
    setError(undefined);
    try {
      await editing.edit(activity.id, { action: "replace", place_id: placeId });
      onDone(`${name} replaced by ${choice}. The budget was worked out again.`);
    } catch (failure) {
      setError(problemFrom(failure, [], {}).form);
    }
  }

  return (
    <section aria-label={`Places to go instead of ${name}`} className="flex flex-col gap-2">
      <h5 className="text-small font-medium text-ink-900">Replace with a nearby place</h5>
      {error && (
        <p role="alert" className="rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700">
          {error}
        </p>
      )}
      {near.isPending ? (
        <Skeleton className="h-20" />
      ) : near.error ? (
        <p className="text-small text-ink-600">We couldn't load nearby places. Please try again.</p>
      ) : near.data.items.length === 0 ? (
        <p className="text-small text-ink-600">{EMPTY[near.data.reason ?? ""] ?? "No nearby places to offer."}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {near.data.items.map((c) => {
            const choice = c.place.name.value ?? "an unnamed place";
            return (
              <li key={c.place.id} className="flex flex-col gap-2 rounded-input border border-line bg-surface p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <MapPin aria-hidden="true" className="size-3.5 shrink-0 text-ink-600" />
                  <span className="font-medium text-ink-900">{choice}</span>
                  <SourceBadge source={c.place.name.source} />
                </div>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-small text-ink-900">
                  <FactValue fact={c.distance_m}>
                    {(m) => <span className="tabular">{km(m / 1000)} away</span>}
                  </FactValue>
                  {c.fee && (
                    <span className="inline-flex items-center gap-1.5">
                      <Wallet aria-hidden="true" className="size-3.5 text-ink-600" />
                      <span className="sr-only">Entry fee per person: </span>
                      <FactValue fact={c.fee}>{(value) => <RangeValue value={value} />}</FactValue>
                    </span>
                  )}
                </div>
                {c.why.value && <p className="text-small text-ink-600">{c.why.value}</p>}
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  className="self-start"
                  loading={editing.pending}
                  aria-label={`Go to ${choice} instead`}
                  onClick={() => void choose(c.place.id, choice)}
                >
                  Choose
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
