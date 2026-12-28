import { ArrowLeft, CalendarDays, Printer, Users } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { Button, buttonVariants } from "@/design-system/primitives/button";
import { EmptyState, ErrorState } from "@/design-system/primitives/states";
import { BudgetView } from "@/features/budget/BudgetView";
import { DaySection } from "@/features/itinerary/DaySection";
import { WorkspaceSkeleton } from "@/features/itinerary/ItineraryWorkspace";
import { useVersion } from "@/features/itinerary/useVersion";
import { tripDates } from "@/features/trips/trip-format";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";
import type { Trip, VersionRead } from "@/lib/api/generated";

/** The document itself: what the trip page shows, without its controls or the map. */
function PrintablePlan({ trip, version }: { trip: Trip; version: VersionRead }) {
  const { name, region, country } = trip.destination;
  const place = [region, country].filter((part) => part && part !== name).join(", ");
  return (
    <div className="flex flex-col gap-10">
      <header className="flex flex-col gap-1">
        <h1 className="font-display text-display-sm text-ink-900">{name}</h1>
        {place && <p className="text-body text-ink-600">{place}</p>}
        <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-small text-ink-900">
          <li className="flex items-center gap-1.5">
            <CalendarDays aria-hidden="true" className="size-4 text-ink-600" />
            <span className="tabular">{tripDates(trip)}</span>
            <span className="text-ink-600">
              · {trip.days} {trip.days === 1 ? "day" : "days"}
            </span>
          </li>
          <li className="flex items-center gap-1.5">
            <Users aria-hidden="true" className="size-4 text-ink-600" />
            {trip.travellers} {trip.travellers === 1 ? "traveller" : "travellers"}
          </li>
        </ul>
      </header>
      {version.days.map((day) => (
        <DaySection key={day.day} day={day} />
      ))}
      <div className="break-before-page">
        <BudgetView version={version} trip={trip} />
      </div>
    </div>
  );
}

/**
 * The plan as a page to print or save as a PDF (ITIN-08, T-408). The browser's own
 * "Save as PDF" makes the file, so the server needs no PDF library (ADR 0065). It is
 * the traveller's own copy, so their notes and budget are in it, and it shows the
 * plan the trip page shows: the approved one, or the newest while none is.
 */
export function PrintTripPage() {
  const { tripId = "" } = useParams();
  const trip = useTrip(tripId);
  const versionId = trip.data ? (trip.data.approved_version_id ?? trip.data.current_version_id) : null;
  const version = useVersion(versionId);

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
  } else if (!trip.data || !version.data) {
    body = <EmptyState title="No plan yet" description="There is nothing to print until the trip has a plan." />;
  } else {
    body = <PrintablePlan trip={trip.data} version={version.data} />;
  }
  const ready = Boolean(trip.data && version.data);

  return (
    <div className="min-h-screen">
      <header className="flex flex-wrap items-center justify-between gap-3 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3 print:hidden">
        <Link to={`/trips/${tripId}`} className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Back to the trip
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-small text-ink-600">In the print window, choose "Save as PDF" as the printer.</p>
          <Button type="button" disabled={!ready} onClick={() => window.print()}>
            <Printer aria-hidden="true" />
            Save as PDF
          </Button>
        </div>
      </header>
      <main id="main" className="outline-none mx-auto max-w-3xl px-6 py-10 print:max-w-none print:px-0 print:py-0">
        {body}
      </main>
    </div>
  );
}
