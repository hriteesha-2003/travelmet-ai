import { MessageSquarePlus } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { Checkbox } from "@/design-system/primitives/checkbox";
import { Label } from "@/design-system/primitives/label";
import { Textarea } from "@/design-system/primitives/textarea";
import { planningPath, startError } from "@/features/planning/usePlanning";
import type { VersionRead } from "@/lib/api/generated";

import { useSubmitReview } from "./useReview";

const MAX_NOTE = 500;

/**
 * "Request changes" (S7, PLAN-17, T-212): say what should change and which days. Those
 * days are planned again with the note, pinned stops stay, the other days are kept,
 * and the new plan comes back for review. The planning screen shows the progress.
 */
export function RequestChanges({ version, disabled }: { version: VersionRead; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [days, setDays] = useState<number[]>(() => version.days.map((d) => d.day));
  const [tried, setTried] = useState(false);
  const submit = useSubmitReview(version.id);
  const navigate = useNavigate();
  const noteId = useId();
  const errorId = useId();

  if (!open) {
    return (
      <Button variant="secondary" onClick={() => setOpen(true)} disabled={disabled}>
        <MessageSquarePlus aria-hidden="true" />
        Request changes
      </Button>
    );
  }

  const blank = note.trim() === "";
  const noDays = days.length === 0;
  const every = days.length === version.days.length;

  function send() {
    setTried(true);
    if (blank || noDays) return;
    submit.mutate(
      { decision: "request_changes", note: note.trim(), days: every ? undefined : days },
      { onSuccess: (accepted) => navigate(planningPath(version.trip_id, accepted.job_id)) },
    );
  }

  return (
    <section aria-labelledby={`${noteId}-title`} className="flex w-full flex-col gap-3 rounded-card border border-line bg-paper p-4">
      <h2 id={`${noteId}-title`} className="text-body font-medium text-ink-900">
        Request changes
      </h2>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={noteId}>What should change?</Label>
        <Textarea
          id={noteId}
          value={note}
          maxLength={MAX_NOTE}
          onChange={(e) => setNote(e.target.value)}
          aria-invalid={tried && blank}
          aria-describedby={tried && blank ? errorId : undefined}
          placeholder="For example: more street food, and a slower morning on day 2."
        />
        {tried && blank && (
          <p id={errorId} className="text-small text-coral-700">
            Say what you'd like changed.
          </p>
        )}
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-small font-medium text-ink-900">Days to plan again</legend>
        <div className="flex flex-wrap gap-4">
          {version.days.map((d) => {
            const id = `${noteId}-day-${d.day}`;
            return (
              <div key={d.day} className="flex items-center gap-2">
                <Checkbox
                  id={id}
                  checked={days.includes(d.day)}
                  onCheckedChange={(checked) =>
                    setDays((now) => (checked === true ? [...now, d.day].sort((a, b) => a - b) : now.filter((x) => x !== d.day)))
                  }
                />
                <Label htmlFor={id}>Day {d.day}</Label>
              </div>
            );
          })}
        </div>
        {tried && noDays && <p className="text-small text-coral-700">Pick at least one day.</p>}
      </fieldset>
      <p className="text-small text-ink-600">
        Pinned stops stay, and the days you don't pick are kept as they are. The new plan comes back here for review.
      </p>
      {submit.error != null && (
        <p role="alert" className="text-small text-coral-700">
          {startError(submit.error)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button onClick={send} loading={submit.isPending}>
          Plan {every ? "the trip" : days.length === 1 ? `day ${days[0]}` : "these days"} again
        </Button>
        <Button variant="ghost" onClick={() => setOpen(false)} disabled={submit.isPending}>
          Cancel
        </Button>
      </div>
    </section>
  );
}
