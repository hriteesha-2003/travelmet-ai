import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical } from "lucide-react";
import type { CSSProperties, KeyboardEvent, ReactNode } from "react";

import type { Activity } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { describePlace } from "./reorder";
import { useReorder } from "./reorder-context";

export interface SortableParts {
  ref: (node: HTMLElement | null) => void;
  style: CSSProperties;
  handle: ReactNode;
  moving: string | null;
}

/** The parts ActivityCard needs to be dragged: its node, its motion and its handle. */
export function useSortableCard(activity: Activity): SortableParts {
  const reorder = useReorder();
  const { setNodeRef, setActivatorNodeRef, transform, transition, listeners, isDragging } = useSortable({
    id: activity.id,
  });
  const picked = reorder?.picked?.id === activity.id ? reorder.picked : null;
  const name = activity.place.name.value ?? "this stop";

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (!reorder) return;
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      if (picked) reorder.drop();
      else reorder.pickUp(activity.id);
    } else if (picked && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      reorder.move(event.key === "ArrowDown" ? 1 : -1);
    } else if (picked && event.key === "Escape") {
      event.preventDefault();
      reorder.cancel();
    }
  }

  const handle = (
    <button
      ref={setActivatorNodeRef}
      type="button"
      aria-label={`Move ${name}`}
      aria-pressed={Boolean(picked)}
      aria-describedby={reorder?.helpId}
      onKeyDown={onKeyDown}
      onBlur={() => picked && reorder?.cancel()}
      className={cn(
        "-my-1 ml-auto inline-flex size-9 cursor-grab touch-none items-center justify-center rounded-md text-ink-600 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring active:cursor-grabbing",
        picked && "bg-accent text-ink-900",
      )}
      {...listeners}
    >
      <GripVertical aria-hidden="true" className="size-4" />
    </button>
  );

  return {
    ref: setNodeRef,
    style: { transform: CSS.Translate.toString(transform), transition, zIndex: isDragging ? 10 : undefined },
    handle,
    moving: picked && reorder ? describePlace(reorder.days, activity.id, picked.target) : null,
  };
}
