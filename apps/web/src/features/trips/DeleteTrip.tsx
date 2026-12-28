import { Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/design-system/primitives/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/design-system/primitives/dialog";
import { toast } from "@/design-system/primitives/toast";
import { startError } from "@/features/planning/usePlanning";
import { apiFetch } from "@/lib/api/client";
import type { Trip } from "@/lib/api/generated";

/** TRIP-06 (T-210): the trip with every plan, version and job, after asking. No undo. */
export function DeleteTrip({ trip }: { trip: Trip }) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const remove = useMutation({
    mutationFn: () => apiFetch<null>(`/trips/${trip.id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ["trip", trip.id] });
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
      toast.success(`Your trip to ${trip.destination.name} was deleted.`);
      navigate("/dashboard");
    },
  });
  const planning = trip.status === "planning";

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) remove.reset();
      }}
    >
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <Trash2 aria-hidden="true" />
        Delete trip
      </Button>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete your trip to {trip.destination.name}?</DialogTitle>
          <DialogDescription>
            The trip, every plan and version of it, and its planning history are deleted now. This can't be undone.
          </DialogDescription>
        </DialogHeader>
        {planning && (
          <p className="text-small text-ink-900">A plan is being made. Stop it or wait for it before deleting.</p>
        )}
        {remove.error != null && (
          <p role="alert" className="text-small text-coral-700">
            {startError(remove.error)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="secondary">
              Keep the trip
            </Button>
          </DialogClose>
          <Button variant="danger" onClick={() => remove.mutate()} loading={remove.isPending} disabled={planning}>
            Delete the trip
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
