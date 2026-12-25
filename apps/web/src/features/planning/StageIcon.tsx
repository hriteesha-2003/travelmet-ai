import { AlertTriangle, Check, Loader2, RotateCw } from "lucide-react";
import { m } from "motion/react";
import { useState, type ReactNode } from "react";

import { MICRO } from "@/design-system/motion/tokens";
import { useStill } from "@/lib/use-media";

import type { Stage } from "./stages";

const ICON: Record<Stage["state"], ReactNode> = {
  running: <Loader2 aria-hidden="true" className="size-4 animate-spin text-ink-600" />,
  retrying: <RotateCw aria-hidden="true" className="size-4 text-ink-600" />,
  done: <Check aria-hidden="true" className="size-4 text-moss-600" />,
  failed: <AlertTriangle aria-hidden="true" className="size-4 text-coral-700" />,
};

/**
 * A stage's icon. When a stage the traveller watched running finishes, its check pops
 * in (T-405, §14's motion map). That happens only once the stage's event has arrived,
 * so the motion never claims work that isn't happening (AC-26). A stage that was
 * already done when the page opened, or any stage under reduced motion, just shows it.
 */
export function StageIcon({ state }: { state: Stage["state"] }) {
  const still = useStill();
  const [watched] = useState(state !== "done"); // as it was when the row appeared
  if (state !== "done" || still || !watched) return ICON[state];
  return (
    <m.span
      data-motion="completed"
      className="inline-flex"
      initial={{ opacity: 0, scale: 0.4 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={MICRO}
    >
      {ICON.done}
    </m.span>
  );
}
