import { closestCenter, DndContext, type DragEndEvent, PointerSensor, useDroppable, useSensor, useSensors } from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { type ReactNode, useId, useState } from "react";

import { toast } from "@/design-system/primitives/toast";
import { problemFrom } from "@/features/auth/form-errors";
import type { Day } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import type { Editing } from "./editing";
import { describePlace, type Place, placeOf, placesInDay, samePlace, step } from "./reorder";
import { type Picked, ReorderContext, type Reordering } from "./reorder-context";

const nameOf = (days: Day[], id: string) =>
  days.flatMap((d) => d.slots).find((s) => s.id === id)?.place.name.value ?? "This stop";

/**
 * Reordering stops within and across days (T-203, ITIN-04). A pointer drags a card by
 * its handle (@dnd-kit). The keyboard uses the same handle: Space or Enter picks the
 * stop up, the arrow keys choose its place, across days too, Space or Enter puts it
 * there, and Escape cancels. Each step is announced. The editor's "Move to" is the
 * one-pointer way (WCAG 2.5.7). The API sets the times and the budget.
 */
export function ReorderProvider({ days, editing, children }: { days: Day[]; editing: Editing; children: ReactNode }) {
  const helpId = useId();
  const [picked, setPicked] = useState<Picked | null>(null);
  const [message, setMessage] = useState("");
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  async function send(id: string, to: Place): Promise<boolean> {
    const name = nameOf(days, id);
    const from = placeOf(days, id);
    if (!from || samePlace(from, to)) {
      setMessage(`${name} stays where it was.`);
      return false;
    }
    setMessage(`Moving ${name}…`);
    try {
      await editing.edit(id, { action: "move", day: to.day, index: to.index });
      setMessage(`${name} moved to day ${to.day}. Times and the budget were worked out again.`);
      return true;
    } catch (failure) {
      const text = problemFrom(failure, [], {}).form ?? "We couldn't move that stop.";
      setMessage(text);
      toast.error(text);
      return false;
    }
  }

  const value: Reordering = {
    days,
    picked,
    helpId,
    send,
    pickUp: (id) => {
      const from = placeOf(days, id);
      if (!from) return;
      const name = nameOf(days, id);
      setPicked({ id, name, target: from });
      setMessage(`${name} picked up. ${describePlace(days, id, from)}. Use the arrow keys, then Space to drop.`);
    },
    move: (delta) => {
      if (!picked) return;
      const target = step(days, picked.id, picked.target, delta);
      setPicked({ ...picked, target });
      setMessage(describePlace(days, picked.id, target));
    },
    drop: () => {
      if (!picked) return;
      setPicked(null);
      void send(picked.id, picked.target);
    },
    cancel: () => {
      if (!picked) return;
      setPicked(null);
      setMessage(`Move cancelled. ${picked.name} stays where it was.`);
    },
  };

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over) return;
    const id = String(active.id);
    const overId = String(over.id);
    const to = overId.startsWith("day:")
      ? (() => {
          const day = Number(overId.slice(4));
          return { day, index: placesInDay(days, id, day) - 1 };
        })()
      : placeOf(days, overId);
    if (to) void send(id, to);
  }

  return (
    <ReorderContext.Provider value={value}>
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
        {children}
      </DndContext>
      <p id={helpId} className="sr-only">
        Press Space or Enter to pick up the stop. Use the up and down arrow keys to choose its new place, across days
        too. Press Space or Enter to put it there, or Escape to cancel.
      </p>
      <p role="status" aria-live="polite" className="sr-only">
        {message}
      </p>
    </ReorderContext.Provider>
  );
}

/** One day's stops as a sortable list, and the day itself as a place to drop on. */
export function DayDropZone({ day, children }: { day: Day; children: ReactNode }) {
  const { setNodeRef, isOver } = useDroppable({ id: `day:${day.day}` });
  return (
    <SortableContext items={day.slots.map((s) => s.id)} strategy={verticalListSortingStrategy}>
      <div ref={setNodeRef} className={cn("flex flex-col gap-4 rounded-card", isOver && "ring-2 ring-ring/40")}>
        {children}
      </div>
    </SortableContext>
  );
}

