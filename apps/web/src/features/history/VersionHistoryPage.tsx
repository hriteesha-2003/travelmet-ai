import { ArrowLeft, History, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { Button, buttonVariants } from "@/design-system/primitives/button";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { ErrorState } from "@/design-system/primitives/states";
import { useIsDemo } from "@/features/auth/auth-context";
import { VersionPill } from "@/features/itinerary/VersionPill";
import { startError } from "@/features/planning/usePlanning";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";
import type { VersionSummary } from "@/lib/api/generated";
import { count, fullDate, money } from "@/lib/format";

import { useRestoreVersion, useVersionHistory } from "./useHistory";

const ORIGIN: Record<VersionSummary["created_from"], string> = {
  generation: "Planned",
  edit: "Edited",
  assistant: "Changed by the assistant",
  restore: "Restored",
};

const plural = (n: number, word: string) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;

/** Where a version came from, in words: "Restored from version 1", "Edited from version 2". */
function origin(v: VersionSummary): string {
  const from = v.derived_from ? ` from version ${v.derived_from.version}` : "";
  return `${ORIGIN[v.created_from]}${from}`;
}

/** What changed, from the API's comparison of the two plans; nothing is guessed here. */
function whatChanged(v: VersionSummary): string[] {
  const c = v.changes;
  if (!c) return ["The first plan for this trip."];
  const out: string[] = [];
  if (c.days_changed.length === 0) out.push(`Same days and stops as version ${c.compared_with}.`);
  else {
    const days = c.days_changed.map((d) => `day ${d}`).join(", ");
    out.push(`Compared with version ${c.compared_with}: ${days} changed.`);
  }
  if (c.stops_added) out.push(`${plural(c.stops_added, "stop")} added.`);
  if (c.stops_removed) out.push(`${plural(c.stops_removed, "stop")} removed.`);
  if (c.typical_delta_minor && v.currency) {
    const amount = money(Math.abs(c.typical_delta_minor), v.currency);
    out.push(c.typical_delta_minor < 0 ? `${amount} cheaper.` : `${amount} more.`);
  }
  return out;
}

function RestoreControl({ version, tripId }: { version: VersionSummary; tripId: string }) {
  const [confirming, setConfirming] = useState(false);
  const restore = useRestoreVersion(tripId);
  if (!confirming) {
    return (
      <Button size="sm" variant="secondary" onClick={() => setConfirming(true)}>
        <RotateCcw aria-hidden="true" />
        Restore version {version.version}
      </Button>
    );
  }
  return (
    <div className="flex flex-col gap-2 rounded-input bg-tint-200 p-3">
      <p className="text-small text-ink-900">
        Bring back version {version.version} exactly as it was, as a new version to review? Your current plan stays in
        this history.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => restore.mutate(version.id)} loading={restore.isPending}>
          Restore version {version.version}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setConfirming(false)} disabled={restore.isPending}>
          Keep the current plan
        </Button>
      </div>
      {restore.error != null && (
        <p role="alert" className="text-small text-coral-700">
          {startError(restore.error)}
        </p>
      )}
    </div>
  );
}

function VersionRow({
  version,
  current,
  tripId,
  restorable,
}: {
  version: VersionSummary;
  current: boolean;
  tripId: string;
  restorable: boolean;
}) {
  return (
    <li className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4" data-version={version.version}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-h3 text-ink-900">
          Version {version.version}
          {current && <span className="ml-2 text-caption font-normal text-ink-600">Current</span>}
        </h2>
        <VersionPill version={version} />
      </div>
      <p className="text-small text-ink-600">
        {origin(version)}
        {version.created_at && ` · ${fullDate(version.created_at)}`}
        {` · ${plural(version.stops ?? 0, "stop")}`}
        {version.typical_minor != null && version.currency && ` · ${money(version.typical_minor, version.currency)} typical`}
      </p>
      <ul className="flex flex-col gap-0.5 text-small text-ink-900">
        {whatChanged(version).map((line) => (
          <li key={line}>{line}</li>
        ))}
        {version.issues.critical > 0 && <li>{plural(version.issues.critical, "critical issue")} to review.</li>}
      </ul>
      {restorable && !current && <RestoreControl version={version} tripId={tripId} />}
    </li>
  );
}

/** S12 Version history (T-209, ITIN-06): every version of the plan, and restore. */
export function VersionHistoryPage() {
  const { tripId = "" } = useParams();
  const trip = useTrip(tripId);
  const history = useVersionHistory(tripId);
  const demo = useIsDemo(); // read-only: can't restore (§16.2)
  const error = trip.error ?? history.error;
  const restorable = !demo && trip.data?.status !== "planning";

  let body;
  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    body = (
      <ErrorState
        title={notFound ? "We couldn't find this trip" : "We couldn't load this trip's history"}
        description={notFound ? undefined : "Please try again in a moment."}
        requestId={error instanceof ApiError ? error.requestId : null}
      />
    );
  } else if (!history.data || trip.isPending) {
    body = (
      <div className="flex flex-col gap-3" aria-hidden="true">
        <Skeleton className="h-28 w-full" />
        <Skeleton className="h-28 w-full" />
      </div>
    );
  } else if (history.data.items.length === 0) {
    body = <p className="text-body text-ink-600">This trip has no plans yet.</p>;
  } else {
    body = (
      <>
        {trip.data?.status === "planning" && (
          <p className="mb-4 text-small text-ink-600">A new plan is being made; restoring waits until it is ready.</p>
        )}
        <ol aria-label="Versions, newest first" className="flex flex-col gap-3">
          {history.data.items.map((v) => (
            <VersionRow
              key={v.id}
              version={v}
              current={v.id === trip.data?.current_version_id}
              tripId={tripId}
              restorable={restorable}
            />
          ))}
        </ol>
      </>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Link to={`/trips/${tripId}`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Back to the trip
        </Link>
      </header>
      <main id="main" className="outline-none mx-auto max-w-3xl px-6 py-10">
        <h1 className="mb-6 flex items-center gap-2 font-display text-h1 text-ink-900">
          <History aria-hidden="true" className="size-6 text-ink-600" />
          {trip.data ? `Plans for ${trip.data.destination.name}` : "Version history"}
        </h1>
        {body}
      </main>
    </div>
  );
}
