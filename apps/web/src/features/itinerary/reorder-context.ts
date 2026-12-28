import { createContext, useContext } from "react";

import type { Day } from "@/lib/api/generated";

import type { Place } from "./reorder";

export interface Picked {
  id: string;
  name: string;
  target: Place;
}

export interface Reordering {
  days: Day[];
  picked: Picked | null;
  helpId: string;
  pickUp: (id: string) => void;
  move: (delta: number) => void;
  drop: () => void;
  cancel: () => void;
  /** Moves the stop and says how it went; shared by drag, keyboard and the editor.
   * True if it moved. */
  send: (id: string, to: Place) => Promise<boolean>;
}

export const ReorderContext = createContext<Reordering | null>(null);

export const useReorder = () => useContext(ReorderContext);
