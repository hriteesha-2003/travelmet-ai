import { Sparkles } from "lucide-react";
import { useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { type Modifier, startError, useStartPlanning } from "@/features/planning/usePlanning";

const CHOICES: { modifier: Modifier; label: string; what: string }[] = [
  { modifier: "cheaper", label: "Cheaper", what: "Free and low-cost places first. Your stay tier stays the same." },
  { modifier: "more_relaxed", label: "More relaxed", what: "Fewer stops a day, with more time at each." },
  { modifier: "more_attractions", label: "More attractions", what: "More sights a day." },
];

/**
 * Plan the whole trip again for one wish (T-206, PLAN-09). Pinned stops stay. The
 * result is a new version to review, and the planning screen shows the progress.
 */
export function ChangeWholePlan({ tripId }: { tripId: string }) {
  const [chosen, setChosen] = useState<Modifier | null>(null);
  const start = useStartPlanning(tripId);
  const choice = CHOICES.find((c) => c.modifier === chosen);

  return (
    <section aria-labelledby="change-plan" className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4">
      <h2 id="change-plan" className="flex items-center gap-2 text-h3 text-ink-900">
        <Sparkles aria-hidden="true" className="size-4 text-ink-600" />
        Change the whole plan
      </h2>
      <div role="group" aria-label="What to change" className="flex flex-wrap gap-2">
        {CHOICES.map((c) => (
          <Button
            key={c.modifier}
            type="button"
            size="sm"
            variant="secondary"
            aria-pressed={chosen === c.modifier}
            onClick={() => setChosen(c.modifier)}
          >
            {c.label}
          </Button>
        ))}
      </div>
      {choice && (
        <div className="flex flex-col gap-2">
          <p className="text-small text-ink-900">
            {choice.what} Every day is planned again. Pinned stops stay, and you'll review the new plan before it's kept.
          </p>
          {start.error && (
            <p role="alert" className="rounded-input bg-coral-500/10 px-3 py-2 text-small text-coral-700">
              {startError(start.error)}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" loading={start.isPending} onClick={() => start.mutate({ modifier: choice.modifier })}>
              Plan it {choice.label.toLowerCase()}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setChosen(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
