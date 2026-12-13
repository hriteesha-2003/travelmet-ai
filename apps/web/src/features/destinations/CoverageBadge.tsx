import { Badge } from "@/design-system/primitives/badge";

import { COVERAGE, type CoverageTier } from "./coverage";

/** The tier as text, never colour alone (§14 honest-data states). */
export function CoverageBadge({ tier }: { tier: CoverageTier }) {
  const { label, variant } = COVERAGE[tier];
  return <Badge variant={variant}>{label}</Badge>;
}
