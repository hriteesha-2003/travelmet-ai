import { ArrowLeft, History, Pencil } from "lucide-react";
import { useMemo, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import { CoverageBanner } from "@/design-system/honest-data/CoverageBanner";
import { buttonVariants } from "@/design-system/primitives/button";
import { EmptyState, ErrorState } from "@/design-system/primitives/states";
import { AssistantPanel } from "@/features/assistant/AssistantPanel";
import { useIsDemo } from "@/features/auth/auth-context";
import { RatingContext } from "@/features/feedback/feedback";
import { useSupportedDestinations } from "@/features/destinations/useSupportedDestinations";
import { PlanTripButton } from "@/features/planning/PlanTripButton";
import { ShareTrip } from "@/features/sharing/ShareTrip";
import { planningPath } from "@/features/planning/usePlanning";
import { DeleteTrip } from "@/features/trips/DeleteTrip";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";
import type { Trip, VersionRead } from "@/lib/api/generated";

import { canEdit, useActivityEditing } from "./editing";
import { ItineraryWorkspace, WorkspaceSkeleton } from "./ItineraryWorkspace";
import { useVersion } from "./useVersion";
import { VersionPill } from "./VersionPill";

function Notice({ children, action }: { children: ReactNode; action: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-card border border-line bg-surface p-4 text-small text-ink-900">
      <p>{children}</p>
      {action}
    </div>
  );
}

/** What is happening to the trip besides the plan shown: a newer plan, one being made,
 * or details changed since the plan was made (TRIP-05, T-210). */
function TripNotice({ trip, demo }: { trip: Trip; demo: boolean }) {
  if (trip.out_of_date && trip.current_version_id && trip.status !== "planning") {
    return (
      <Notice action={demo ? null : <PlanTripButton tripId={trip.id} destination={trip.destination.name} />}>
        The trip's details changed after this plan was made. Plan again to match them; pinned stops aren't kept.
      </Notice>
    );
  }
  if (trip.status === "in_review" && trip.current_version_id) {
    return (
      <Notice
        action={
          <Link to={`/trips/${trip.id}/review`} className={buttonVariants({ size: "sm" })}>
            Review plan
          </Link>
        }
      >
        {trip.approved_version_id ? "A new plan is waiting for your review." : "This plan is waiting for your review."}
      </Notice>
    );
  }
  if (trip.status === "planning" && trip.active_job_id) {
    return (
      <Notice
        action={
          <Link
            to={planningPath(trip.id, trip.active_job_id)}
            className={buttonVariants({ variant: "secondary", size: "sm" })}
          >
            See progress
          </Link>
        }
      >
        A new plan is being made.
      </Notice>
    );
  }
  return null;
}

/** The workspace, with the stop controls where the plan can be changed (T-202). */
function EditableWorkspace({ trip, version, demo }: { trip: Trip; version: VersionRead; demo: boolean }) {
  const editing = useActivityEditing(trip, version, canEdit(trip, version, demo));
  // PERS-01 (T-306): any plan shown can be rated, edited or not; the demo writes nothing.
  const rating = useMemo(() => (demo ? null : { tripId: trip.id, versionId: version.id }), [demo, trip.id, version.id]);
  return (
    <RatingContext.Provider value={rating}>
      <ItineraryWorkspace trip={trip} version={version} status={<VersionPill version={version} />} editing={editing} />
    </RatingContext.Provider>
  );
}

/**
 * S8 for one trip: its approved plan, or its newest one while none is approved
 * (§11.3 "Approve marks the final version").
 */
export function TripPage() {
  const { tripId = "" } = useParams();
  const trip = useTrip(tripId);
  const versionId = trip.data ? (trip.data.approved_version_id ?? trip.data.current_version_id) : null;
  const version = useVersion(versionId);
  const insufficient = trip.data?.destination.tier === "insufficient";
  const supported = useSupportedDestinations(insufficient && !versionId);
  const demo = useIsDemo(); // read-only: can't plan (T-131)

  const error = trip.error ?? version.error;
  let body: ReactNode;
  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    body = (
      <ErrorState
        title={notFound ? "We couldn't find this trip" : "We couldn't load this trip"}
        description={notFound ? undefined : "Please try again in a moment."}
        requestId={error instanceof ApiError ? error.requestId : null}
      />
    );
  } else if (trip.isPending || (versionId && version.isPending)) {
    body = <WorkspaceSkeleton />;
  } else if (!trip.data) {
    body = null;
  } else if (!versionId || !version.data) {
    const plannable = !demo && trip.data.status === "draft" && trip.data.destination.tier !== "insufficient";
    body = (
      <>
        <TripNotice trip={trip.data} demo={demo} />
        {/* §8.7: say why an Insufficient trip can't be planned, and where can. */}
        {insufficient && <CoverageBanner tier="insufficient" supported={supported.data} className="mb-6" />}
        <EmptyState
          title="No plan yet"
          description={`Your trip to ${trip.data.destination.name} has no itinerary yet.`}
          action={
            plannable ? <PlanTripButton tripId={trip.data.id} destination={trip.data.destination.name} /> : undefined
          }
        />
      </>
    );
  } else {
    body = (
      <>
        <TripNotice trip={trip.data} demo={demo} />
        <EditableWorkspace trip={trip.data} version={version.data} demo={demo} />
      </>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center justify-between gap-2 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Link to="/dashboard" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Your trips
        </Link>
        <div className="flex flex-wrap items-center gap-1">
          {trip.data && <AssistantPanel trip={trip.data} demo={demo} />}
          {trip.data && versionId && <ShareTrip trip={trip.data} versionId={versionId} demo={demo} />}
          {versionId && (
            <Link to={`/trips/${tripId}/versions`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
              <History aria-hidden="true" />
              Version history
            </Link>
          )}
          {trip.data && !demo && trip.data.status !== "planning" && (
            <Link to={`/trips/${tripId}/edit`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
              <Pencil aria-hidden="true" />
              Edit trip
            </Link>
          )}
          {trip.data && !demo && <DeleteTrip trip={trip.data} />}
        </div>
      </header>
      <main id="main" className="outline-none mx-auto max-w-3xl px-6 xl:max-w-7xl py-10">
        {body}
      </main>
    </div>
  );
}
