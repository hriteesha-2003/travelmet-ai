import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router";

import { PageLoading } from "@/app/PageLoading";
import { Badge } from "@/design-system/primitives/badge";
import { buttonVariants } from "@/design-system/primitives/button";
import { EmptyState, ErrorState } from "@/design-system/primitives/states";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";
import type { Day, VersionRead } from "@/lib/api/generated";

import { ReviewBar } from "./ReviewBar";
import { useVersion } from "./useReview";

const STATUS: Record<VersionRead["status"], { label: string; variant: "info" | "warning" | "success" | "sand" }> = {
  proposed: { label: "Ready for review", variant: "info" },
  needs_review: { label: "Needs review", variant: "warning" },
  approved: { label: "Approved", variant: "success" },
  rejected: { label: "Rejected", variant: "sand" },
  superseded: { label: "Replaced", variant: "sand" },
};

/** One day, briefly: the full workspace (S8, T-127) replaces this list. */
function DaySummary({ day }: { day: Day }) {
  return (
    <li className="rounded-card border border-line bg-surface p-4">
      <h3 className="text-h3 text-ink-900">
        Day {day.day}
        {day.title.value && <span className="text-ink-600"> · {day.title.value}</span>}
      </h3>
      <ol className="mt-2 flex flex-col gap-1 text-small text-ink-900">
        {day.slots.map((activity) => (
          <li key={activity.id} className="flex gap-2">
            <span className="tabular text-ink-600">{activity.start}</span>
            {activity.place.name.value ?? "Name unavailable"}
          </li>
        ))}
      </ol>
    </li>
  );
}

/** S7 Review proposal: the trip's newest plan with the review bar (T-130, ITIN-03). */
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
    body = <PageLoading />;
  } else if (!versionId || !version.data) {
    body = <EmptyState title="No plan to review yet" description="Generate a plan for this trip first." />;
  } else {
    const status = STATUS[version.data.status];
    body = (
      <>
        <div className="flex items-center justify-between gap-3">
          <h1 className="font-display text-h1 text-ink-900">{trip.data?.destination.name}</h1>
          <Badge variant={status.variant}>{status.label}</Badge>
        </div>
        <p className="mt-1 text-small text-ink-600">Plan version {version.data.version}</p>
        <ol aria-label="Days" className="mt-6 flex flex-col gap-3 pb-6">
          {version.data.days.map((day) => (
            <DaySummary key={day.day} day={day} />
          ))}
        </ol>
        <ReviewBar version={version.data} />
      </>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-surface px-6 py-4">
        <Link to="/dashboard" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Your trips
        </Link>
      </header>
      <main className="mx-auto max-w-3xl px-6 pt-10">{body}</main>
    </div>
  );
}
