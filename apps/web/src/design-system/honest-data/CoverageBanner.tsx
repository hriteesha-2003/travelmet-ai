import { CircleCheck, CircleHelp, MapPinned, MapPinOff } from "lucide-react";
import type { ReactNode } from "react";

import type { SupportedDestination } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { COVERAGE, WEB_PRICES_MEANING, type CoverageTier } from "./coverage";
import { CoverageBadge } from "./CoverageBadge";

const LOOK: Record<CoverageTier, { icon: ReactNode; className: string }> = {
  curated: { icon: <CircleCheck />, className: "border-moss-600/40 bg-moss-600/10" },
  map_only: { icon: <MapPinned />, className: "border-sky-500/40 bg-sky-500/10" },
  insufficient: { icon: <MapPinOff />, className: "border-amber-500/50 bg-amber-500/10" },
  unchecked: { icon: <CircleHelp />, className: "border-line bg-tint-200/60" },
};

/**
 * The coverage banner (§14, TRIP-08, §8.7): the destination's tier, named and
 * explained. Shown when a trip is created, and at the top of a Map-only itinerary.
 * An Insufficient one names the destinations that can be planned, when given them.
 */
export function CoverageBanner({
  tier,
  detail,
  supported,
  webPrices = false,
  className,
}: {
  tier: CoverageTier;
  /** A line under the meaning, such as the OSM counts the tier came from. */
  detail?: string | null;
  supported?: SupportedDestination[];
  /** Its costs come from web pages instead of a curated index (ADR 0078). */
  webPrices?: boolean;
  className?: string;
}) {
  const look = LOOK[tier];
  return (
    <div
      data-coverage={tier}
      className={cn("flex gap-3 rounded-card border p-3 text-small text-ink-900", look.className, className)}
    >
      <span aria-hidden="true" className="mt-0.5 text-ink-900 [&_svg]:size-4">
        {look.icon}
      </span>
      <div className="flex min-w-0 flex-col gap-1">
        <CoverageBadge tier={tier} />
        <p>{webPrices ? WEB_PRICES_MEANING : COVERAGE[tier].meaning}</p>
        {detail && <p className="text-caption text-ink-600">{detail}</p>}
        {tier === "insufficient" && supported && supported.length > 0 && (
          <p>
            Fully supported destinations:{" "}
            {supported.map((d) => d.name).join(", ")}.
          </p>
        )}
      </div>
    </div>
  );
}
