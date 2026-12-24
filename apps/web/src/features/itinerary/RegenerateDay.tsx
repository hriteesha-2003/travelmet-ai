import { RefreshCw } from "lucide-react";
import { useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { startError, useStartPlanning } from "@/features/planning/usePlanning";
import type { Day } from "@/lib/api/generated";

/**
 * "Plan day N again" (T-205, PLAN-09): asks first, then starts the job and opens the
 * planning screen. Pinned stops and the other days stay; the result is a new version
 * to review.
 */
export function RegenerateDay({ tripId, day }: { tripId: string; day: Day }) {
  const [asking, setAsking] = useState(false);
  const start = useStartPlanning(tripId);
  const pins = day.slots.filter((s) => s.pinned).length;

  if (!asking) {
    return (
      <Button type="button" size="sm" variant="secondary" className="self-start" onClick={() => setAsking(true)}>
        <RefreshCw aria-hidden="true" />
        Plan day {day.day} again
      </Button>
    );
  }
  return (
    <div role="group" aria-label={`Plan day ${day.day} again`} className="flex flex-col gap-2 rounded-input border border-line bg-paper p-3">
      <p className="text-small text-ink-900">
        Day {day.day} gets new stops.{" "}
        {pins > 0 ? `Your ${pins === 1 ? "pinned stop stays" : `${pins} pinned stops stay`}, and the` : "The"} other
        days don't change. You'll review the new plan before it's kept.
      </p>
      {start.error && (
        <p role="alert" className="rounded-input bg-coral-500/10 px-3 py-2 text-small text-coral-700">
          {startError(start.error)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" loading={start.isPending} onClick={() => start.mutate({ day: day.day })}>
          Plan again
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setAsking(false)}>
          Cancel
        </Button>
      </div>
    </div>
  );
}
