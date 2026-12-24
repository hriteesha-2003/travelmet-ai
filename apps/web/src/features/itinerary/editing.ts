import { useMutation, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { useNavigate } from "react-router";

import { apiFetch } from "@/lib/api/client";
import type { MoveActivity, RemoveActivity, ReplaceActivity, Trip, UpdateActivity, VersionRead } from "@/lib/api/generated";

export type ActivityChange =
  | Omit<UpdateActivity, "revision">
  | Omit<RemoveActivity, "revision">
  | Omit<MoveActivity, "revision">
  | Omit<ReplaceActivity, "revision">;

export interface Editing {
  tripId: string;
  /** Sends one change; resolves to the version it made or changed. */
  edit: (activityId: string, change: ActivityChange) => Promise<VersionRead>;
  pending: boolean;
}

/** Present only where the version shown can be changed (§11.3); null keeps it read-only. */
export const EditingContext = createContext<Editing | null>(null);

export const useEditing = () => useContext(EditingContext);

/**
 * Whether the user can change this version: not the demo (§16.2), only the trip's
 * current version, and not while a plan is being made (ADR 0043). The API enforces
 * the same rules; this only decides whether to offer the controls.
 */
export function canEdit(trip: Trip, version: VersionRead, demo: boolean): boolean {
  return !demo && trip.current_version_id === version.id && trip.status !== "planning";
}

/**
 * `PATCH /versions/{id}/activities/{aid}` (T-202, ITIN-04). The budget comes back
 * worked out again by the API (BUD-04); the browser adds nothing up. The answer is
 * stored as that version, and the trip is read again: an edit of an approved plan
 * makes a new version for review.
 */
export function useEditActivity(trip: Trip, version: VersionRead) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ activityId, change }: { activityId: string; change: ActivityChange }) =>
      apiFetch<VersionRead>(`/versions/${version.id}/activities/${activityId}`, {
        method: "PATCH",
        body: JSON.stringify({ ...change, revision: version.revision ?? 0 }),
      }),
    onSuccess: (result) => {
      queryClient.setQueryData(["version", result.id], result);
      void queryClient.invalidateQueries({ queryKey: ["trip", trip.id] });
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
    },
  });
}

/**
 * The controls for TripPage's workspace, or null where it is read-only. After an edit
 * of an approved plan, which makes a new version (§11.3), the user goes to review it.
 */
export function useActivityEditing(trip: Trip, version: VersionRead, editable: boolean): Editing | null {
  const mutation = useEditActivity(trip, version);
  const navigate = useNavigate();
  if (!editable) return null;
  return {
    tripId: trip.id,
    edit: async (activityId, change) => {
      const result = await mutation.mutateAsync({ activityId, change });
      if (result.id !== version.id) void navigate(`/trips/${trip.id}/review`);
      return result;
    },
    pending: mutation.isPending,
  };
}
