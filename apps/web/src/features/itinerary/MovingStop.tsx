import { m } from "motion/react";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { PANEL } from "@/design-system/motion/tokens";
import { useStill } from "@/lib/use-media";

const Shown = createContext<{ current: boolean } | null>(null);

/** Around the list of days: notes when it has first been shown, so later stops can fade in. */
export function Arrivals({ children }: { children: ReactNode }) {
  const shown = useRef(false);
  useEffect(() => {
    shown.current = true;
  }, []);
  return <Shown.Provider value={shown}>{children}</Shown.Provider>;
}

/**
 * One stop and the leg into it (T-405, §14's motion map). When the plan changes (a
 * stop moved, replaced, removed or opened for editing), the stops glide to their new
 * places instead of jumping, and a stop that wasn't there before fades in. Dragging
 * moves the card inside, so the two motions never pull on the same element. With
 * reduced motion, stops just take their places.
 */
export function MovingStop({ children }: { children: ReactNode }) {
  const still = useStill();
  const shown = useContext(Shown);
  const [arrived] = useState(() => shown?.current === true);
  if (still) return <div className="flex flex-col">{children}</div>;
  return (
    <m.div
      layout="position"
      data-motion="stop"
      initial={arrived ? { opacity: 0 } : false}
      animate={{ opacity: 1 }}
      transition={PANEL}
      className="flex flex-col"
    >
      {children}
    </m.div>
  );
}
