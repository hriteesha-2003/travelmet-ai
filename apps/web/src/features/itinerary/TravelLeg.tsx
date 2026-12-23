import { Bus, Car, CarTaxiFront, Footprints } from "lucide-react";
import type { ReactNode } from "react";

import { isApproximate } from "@/design-system/honest-data/source";
import { FactValue } from "@/design-system/honest-data/SourceBadge";
import type { Leg } from "@/lib/api/generated";
import { km, minutes } from "@/lib/format";

const MODE: Record<Leg["mode"], { word: string; icon: ReactNode }> = {
  walk: { word: "walk", icon: <Footprints /> },
  drive: { word: "drive", icon: <Car /> },
  transit: { word: "by transit", icon: <Bus /> },
  taxi: { word: "taxi", icon: <CarTaxiFront /> },
};

/**
 * The connector between two stops (§14 signature detail): "14 min drive · 4.2 km",
 * on a dotted line. A straight-line estimate says "approximate" (MAP-06).
 */
export function TravelLeg({ leg, from = null }: { leg: Leg; from?: string | null }) {
  const mode = MODE[leg.mode];
  return (
    <div
      data-leg={leg.mode}
      className="ml-5 flex items-center gap-3 border-l-2 border-dotted border-ink-600/40 py-2 pl-4 text-small text-ink-900"
    >
      <span aria-hidden="true" className="text-ink-600 [&_svg]:size-4">
        {mode.icon}
      </span>
      <span className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
        <span className="sr-only">Then </span>
        <FactValue fact={leg.min}>{(value) => <span className="tabular">{minutes(value)}</span>}</FactValue>
        <span>
          {mode.word}
          {from && ` from ${from}`}
        </span>
        <span aria-hidden="true" className="text-ink-600">
          ·
        </span>
        <FactValue fact={leg.km}>{(value) => <span className="tabular">{km(value)}</span>}</FactValue>
        {isApproximate(leg.km.source) && <span className="text-caption text-ink-600">approximate</span>}
      </span>
    </div>
  );
}
