import { type FormEvent, useId, useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { Checkbox } from "@/design-system/primitives/checkbox";
import { Label } from "@/design-system/primitives/label";
import { Textarea } from "@/design-system/primitives/textarea";
import { Field } from "@/features/auth/Field";
import { problemFrom } from "@/features/auth/form-errors";
import { ApiError } from "@/lib/api/client";
import type { Activity } from "@/lib/api/generated";

import type { ActivityChange, Editing } from "./editing";
import { ReplacePicker } from "./ReplacePicker";
import { placeOf, placesInDay } from "./reorder";
import { useReorder } from "./reorder-context";

const NOTE_MAX = 300;
const SELECT = "h-9 rounded-input border border-line bg-surface px-2 text-small text-ink-900 outline-none focus-visible:ring-2 focus-visible:ring-ring";
const ALERT = "rounded-input bg-coral-500/10 px-4 py-3 text-small text-coral-700";
const CHANGED: Record<string, string> = {
  version_changed: "This plan changed since you opened it. Reload the page to see the latest.",
};

/**
 * Change one stop (T-202, ITIN-04): its start time, the user's note, the pin, or
 * remove it. The API works out the budget again; nothing is added up here.
 */
export function ActivityEditor({
  activity,
  editing,
  onDone,
}: {
  activity: Activity;
  editing: Editing;
  onDone: (message: string) => void;
}) {
  const noteId = useId();
  const [start, setStart] = useState(activity.start);
  const [note, setNote] = useState(activity.note ?? "");
  const [pinned, setPinned] = useState(Boolean(activity.pinned));
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [startError, setStartError] = useState<string | undefined>();
  const name = activity.place.name.value ?? "this stop";
  const reorder = useReorder();
  const here = reorder ? placeOf(reorder.days, activity.id) : null;
  const [moveDay, setMoveDay] = useState(here?.day ?? 1);
  const [movePosition, setMovePosition] = useState(here?.index ?? 0);
  const positions = reorder ? placesInDay(reorder.days, activity.id, moveDay) : 0;

  async function moveTo() {
    if (!reorder) return;
    const moved = await reorder.send(activity.id, { day: moveDay, index: Math.min(movePosition, positions - 1) });
    if (moved) onDone(`${name} moved to day ${moveDay}. Times and the budget were worked out again.`);
  }

  async function send(change: ActivityChange, message: string) {
    setError(undefined);
    try {
      await editing.edit(activity.id, change);
      onDone(message);
    } catch (failure) {
      const changed = failure instanceof ApiError ? CHANGED[failure.code] : undefined;
      setError(changed ?? problemFrom(failure, [], {}).form);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(start)) {
      setStartError("Enter a time like 09:30.");
      return;
    }
    setStartError(undefined);
    const change: ActivityChange = { action: "update" };
    if (start !== activity.start) change.start = start;
    if (note.trim() !== (activity.note ?? "")) change.note = note;
    if (pinned !== Boolean(activity.pinned)) change.pinned = pinned;
    if (Object.keys(change).length === 1) {
      onDone("");
      return;
    }
    void send(change, `${name} updated. The budget was worked out again.`);
  }

  return (
    <form
      noValidate
      onSubmit={onSubmit}
      aria-label={`Edit ${name}`}
      className="flex flex-col gap-4 rounded-input border border-line bg-paper p-4"
    >
      {error && (
        <p role="alert" className={ALERT}>
          {error}
        </p>
      )}
      <Field
        label="Start time"
        type="time"
        name="start"
        value={start}
        onChange={(e) => setStart(e.target.value)}
        error={startError}
        hint="The stop moves to the morning, afternoon or evening that fits."
        className="max-w-40"
      />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={noteId}>Your note</Label>
        <Textarea
          id={noteId}
          name="note"
          maxLength={NOTE_MAX}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          aria-describedby={`${noteId}-count`}
        />
        <p id={`${noteId}-count`} className="text-caption text-ink-600">
          {note.length} of {NOTE_MAX} characters. Only you see it.
        </p>
      </div>
      {reorder && here && (
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1.5 text-small font-medium text-ink-900">Move to</legend>
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-caption text-ink-600">
              Day
              <select
                value={moveDay}
                onChange={(e) => {
                  setMoveDay(Number(e.target.value));
                  setMovePosition(0);
                }}
                className={SELECT}
              >
                {reorder.days.map((d) => (
                  <option key={d.day} value={d.day}>
                    Day {d.day}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-caption text-ink-600">
              Position
              <select value={movePosition} onChange={(e) => setMovePosition(Number(e.target.value))} className={SELECT}>
                {Array.from({ length: positions }, (_, i) => (
                  <option key={i} value={i}>
                    {i + 1} of {positions}
                  </option>
                ))}
              </select>
            </label>
            <Button type="button" size="sm" variant="secondary" loading={editing.pending} onClick={() => void moveTo()}>
              Move
            </Button>
          </div>
        </fieldset>
      )}
      <div className="flex items-center gap-2">
        <Checkbox id={`${noteId}-pin`} checked={pinned} onCheckedChange={(v) => setPinned(v === true)} />
        <Label htmlFor={`${noteId}-pin`}>Pin this stop, so a new plan keeps it</Label>
      </div>
      {replacing ? (
        <ReplacePicker activity={activity} editing={editing} onDone={onDone} />
      ) : (
        <Button type="button" size="sm" variant="secondary" className="self-start" onClick={() => setReplacing(true)}>
          Replace with a nearby place
        </Button>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" loading={editing.pending}>
          Save
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => onDone("")}>
          Cancel
        </Button>
        <span className="grow" />
        {confirmRemove ? (
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-small text-ink-900">Remove {name}?</span>
            <Button
              type="button"
              size="sm"
              variant="danger"
              loading={editing.pending}
              onClick={() => void send({ action: "remove" }, `${name} removed. The budget was worked out again.`)}
            >
              Remove
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setConfirmRemove(false)}>
              Keep it
            </Button>
          </span>
        ) : (
          <Button type="button" size="sm" variant="secondary" onClick={() => setConfirmRemove(true)}>
            Remove stop
          </Button>
        )}
      </div>
    </form>
  );
}
