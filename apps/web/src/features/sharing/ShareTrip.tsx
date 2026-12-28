import { CalendarPlus, Copy, FileDown, Link2, Share2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { Button, buttonVariants } from "@/design-system/primitives/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/design-system/primitives/dialog";
import { Input } from "@/design-system/primitives/input";
import { Label } from "@/design-system/primitives/label";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { toast } from "@/design-system/primitives/toast";
import { startError } from "@/features/planning/usePlanning";
import type { Trip } from "@/lib/api/generated";

import { downloadCalendar, printPath, shareUrl, useShareActions, useShareLink } from "./share";

/** The read-only link (ITIN-07): make it, copy it, or stop sharing. */
function LinkSection({ trip, demo }: { trip: Trip; demo: boolean }) {
  const approved = Boolean(trip.approved_version_id);
  const link = useShareLink(trip.id, approved);
  const { create, stop } = useShareActions(trip.id);
  const url = link.data?.token ? shareUrl(link.data.token) : null;
  const failed = create.error ?? stop.error;
  // Each button replaces itself: focus goes to what took its place, not to the page.
  const [done, setDone] = useState<"made" | "stopped" | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const createButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (done === "made") field.current?.focus();
    if (done === "stopped") createButton.current?.focus();
  }, [done, url]);

  const copy = async () => {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      toast.success("Link copied.");
    } catch {
      toast.error("Couldn't copy the link. Select it and copy it yourself.");
    }
  };

  let body;
  if (!approved) {
    body = <p className="text-small text-ink-900">Approve a plan first: a link always shows the approved plan.</p>;
  } else if (link.isPending) {
    body = <Skeleton className="h-10 w-full" />;
  } else if (link.error) {
    body = (
      <p role="alert" className="text-small text-coral-700">
        We couldn't check the link. Please try again.
      </p>
    );
  } else if (url) {
    body = (
      <>
        <Label htmlFor="share-url">Anyone with this link can see the plan</Label>
        <div className="flex flex-wrap gap-2">
          <Input
            ref={field}
            id="share-url"
            readOnly
            value={url}
            className="min-w-0 flex-1 basis-56"
            onFocus={(event) => event.currentTarget.select()}
          />
          <Button type="button" onClick={copy}>
            <Copy aria-hidden="true" />
            Copy link
          </Button>
        </div>
        {!demo && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            className="self-start"
            loading={stop.isPending}
            onClick={() =>
              stop.mutate(undefined, {
                onSuccess: () => {
                  setDone("stopped");
                  toast.success("Sharing stopped. The link no longer works.");
                },
              })
            }
          >
            Stop sharing
          </Button>
        )}
      </>
    );
  } else if (demo) {
    body = <p className="text-small text-ink-900">The demo can't make share links.</p>;
  } else {
    body = (
      <Button
        ref={createButton}
        type="button"
        className="self-start"
        loading={create.isPending}
        onClick={() => create.mutate(undefined, { onSuccess: () => setDone("made") })}
      >
        <Link2 aria-hidden="true" />
        Create a link
      </Button>
    );
  }

  return (
    <section aria-labelledby="share-link-heading" className="flex flex-col gap-3">
      <h3 id="share-link-heading" className="text-body font-medium text-ink-900">
        Read-only link
      </h3>
      {body}
      {failed != null && (
        <p role="alert" className="text-small text-coral-700">
          {startError(failed)}
        </p>
      )}
      <p className="text-caption text-ink-600">
        It shows the approved plan: places, times, routes and costs. Not your name, notes or budget, and nobody can
        change anything through it. It stops working as soon as you stop sharing.
      </p>
    </section>
  );
}

/** The exports (ITIN-08): the plan as a PDF, by the browser's own print, and as a calendar file. */
function ExportSection({ trip, versionId }: { trip: Trip; versionId: string }) {
  const [saving, setSaving] = useState(false);
  const calendar = async () => {
    setSaving(true);
    try {
      await downloadCalendar(versionId);
    } catch (error) {
      toast.error(startError(error));
    } finally {
      setSaving(false);
    }
  };
  return (
    <section aria-labelledby="export-heading" className="flex flex-col gap-3">
      <h3 id="export-heading" className="text-body font-medium text-ink-900">
        Export
      </h3>
      <div className="flex flex-wrap gap-2">
        <Link to={printPath(trip.id)} className={buttonVariants({ variant: "secondary", size: "sm" })}>
          <FileDown aria-hidden="true" />
          Save as PDF
        </Link>
        <Button type="button" variant="secondary" size="sm" loading={saving} onClick={calendar}>
          <CalendarPlus aria-hidden="true" />
          Add to calendar (.ics)
        </Button>
      </div>
      <p className="text-caption text-ink-600">
        The PDF opens the plan as a page to print: choose "Save as PDF" as the printer. The calendar file has one event
        for each stop, at its local time.
      </p>
    </section>
  );
}

/**
 * Share or export a trip (UC-10, T-408): a read-only link to its approved plan,
 * which stops working when sharing stops (ITIN-07), and the plan shown here as a
 * PDF or a calendar file (ITIN-08). The demo can copy and export, not share.
 */
export function ShareTrip({ trip, versionId, demo }: { trip: Trip; versionId: string; demo: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <Share2 aria-hidden="true" />
        Share or export
      </Button>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share or export</DialogTitle>
          <DialogDescription>Your trip to {trip.destination.name}.</DialogDescription>
        </DialogHeader>
        <LinkSection trip={trip} demo={demo} />
        <ExportSection trip={trip} versionId={versionId} />
      </DialogContent>
    </Dialog>
  );
}
