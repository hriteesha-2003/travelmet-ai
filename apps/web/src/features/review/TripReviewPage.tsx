import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router";

import { buttonVariants } from "@/design-system/primitives/button";
import { EmptyState, ErrorState } from "@/design-system/primitives/states";
import { ItineraryWorkspace, WorkspaceSkeleton } from "@/features/itinerary/ItineraryWorkspace";
import { useVersion } from "@/features/itinerary/useVersion";
import { VersionPill } from "@/features/itinerary/VersionPill";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";

import { ReviewBar } from "./ReviewBar";

/** S7 Review proposal: the S8 workspace for the trip's newest plan, with the review bar (T-130, ITIN-03). */
export function TripReviewPage() {
  const { tripId = "" } = useParams();
  const trip = useTrip(tripId);
  const versionId = trip.data?.current_version_id;
  const version = useVersion(versionId);

  const error = trip.error ?? version.error;
  let body;
  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    body = (
      <ErrorState
        title={notFound ? "We couldn't find this plan" : "We couldn't load this plan"}
        description={notFound ? undefined : "Please try again in a moment."}
        requestId={error instanceof ApiError ? error.requestId : null}
      />
    );
  } else if (trip.isPending || (versionId && version.isPending)) {
    body = <WorkspaceSkeleton />;
  } else if (!versionId || !version.data || !trip.data) {
    body = <EmptyState title="No plan to review yet" description="Generate a plan for this trip first." />;
  } else {
    body = (
      <>
        <ItineraryWorkspace trip={trip.data} version={version.data} status={<VersionPill version={version.data} />} />
        <div className="h-6" />
        <ReviewBar version={version.data} />
      </>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Link to="/dashboard" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Your trips
        </Link>
      </header>
      <main id="main" className="outline-none mx-auto max-w-3xl px-6 xl:max-w-7xl pt-10">{body}</main>
    </div>
  );
}
