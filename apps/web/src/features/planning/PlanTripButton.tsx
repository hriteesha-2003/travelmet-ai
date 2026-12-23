import { Sparkles } from "lucide-react";

import { Button } from "@/design-system/primitives/button";
import { toast } from "@/design-system/primitives/toast";

import { startError, useStartPlanning } from "./usePlanning";

/** Starts planning a draft trip (PLAN-01) and opens the planning screen (S6). */
export function PlanTripButton({ tripId, destination }: { tripId: string; destination: string }) {
  const start = useStartPlanning(tripId);
  return (
    <Button
      size="sm"
      aria-label={`Plan the trip to ${destination}`}
      loading={start.isPending}
      onClick={() => start.mutate(undefined, { onError: (error) => toast.error(startError(error)) })}
    >
      {!start.isPending && <Sparkles aria-hidden="true" />}
      Plan this trip
    </Button>
  );
}
