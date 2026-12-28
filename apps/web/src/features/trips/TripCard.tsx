import { CalendarDays, Users, Wallet } from "lucide-react";
import { Link } from "react-router";

import { CoverageBadge } from "@/design-system/honest-data/CoverageBadge";
import { Badge } from "@/design-system/primitives/badge";
import { buttonVariants } from "@/design-system/primitives/button";
import { useIsDemo } from "@/features/auth/auth-context";
import { PlanTripButton } from "@/features/planning/PlanTripButton";
import { planningPath } from "@/features/planning/usePlanning";
import type { Trip } from "@/lib/api/generated";

import { tripBudget, tripDates } from "./trip-format";

const STATUS: Record<Trip["status"], { label: string; variant: "sand" | "info" | "warning" | "success" }> = {
  draft: { label: "Draft", variant: "sand" },
  planning: { label: "Planning", variant: "info" },
  in_review: { label: "In review", variant: "warning" },
  approved: { label: "Approved", variant: "success" },
};

/** One trip on the dashboard (S4 TripCard): where, when, who, budget, status and coverage. */
export function TripCard({ trip }: { trip: Trip }) {
  const demo = useIsDemo(); // read-only: no planning (T-131)
  const status = STATUS[trip.status];
  const { name, region, country } = trip.destination;
  // City-states ("Singapore, Singapore") need no second line.
  const place = [region, country].filter((part) => part && part !== name).join(", ");
  return (
    <article
      aria-labelledby={`trip-${trip.id}`}
      className="lift relative flex h-full flex-col gap-3 overflow-hidden rounded-card border border-line bg-surface p-5 pt-6 shadow-sm"
    >
      <span aria-hidden="true" className="absolute inset-x-0 top-0 h-1.5 bg-brand-gradient" />
      <div className="flex items-start justify-between gap-3">
        <span
          aria-hidden="true"
          className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-brand-gradient text-h3 font-bold text-white shadow-glow"
        >
          {trip.destination.name.slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <h3 id={`trip-${trip.id}`} className="truncate font-display text-h3 text-ink-900">
            {trip.destination.name}
          </h3>
          {place && <p className="truncate text-small text-ink-600">{place}</p>}
        </div>
        <Badge variant={status.variant}>{status.label}</Badge>
      </div>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-small text-ink-900">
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
        <li className="flex items-center gap-1.5">
          <Wallet aria-hidden="true" className="size-4 text-ink-600" />
          <span className="tabular">{tripBudget(trip)}</span>
        </li>
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <CoverageBadge tier={trip.destination.tier} />
        {trip.out_of_date && <Badge variant="warning">Plan out of date</Badge>}
        {!demo && trip.status === "draft" && trip.group !== "past" && trip.destination.tier !== "insufficient" && (
          <span className="ml-auto">
            <PlanTripButton tripId={trip.id} destination={trip.destination.name} />
          </span>
        )}
        {trip.status === "planning" && trip.active_job_id && (
          <Link
            to={planningPath(trip.id, trip.active_job_id)}
            aria-label={`See planning progress for ${trip.destination.name}`}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "ml-auto" })}
          >
            See progress
          </Link>
        )}
        {trip.status === "approved" && trip.approved_version_id && (
          <Link
            to={`/trips/${trip.id}`}
            aria-label={`Open the itinerary for ${trip.destination.name}`}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "ml-auto" })}
          >
            Open itinerary
          </Link>
        )}
        {trip.status === "in_review" && trip.current_version_id && (
          <Link
            to={`/trips/${trip.id}/review`}
            aria-label={`Review the plan for ${trip.destination.name}`}
            className={buttonVariants({ variant: "secondary", size: "sm", className: "ml-auto" })}
          >
            Review plan
          </Link>
        )}
      </div>
    </article>
  );
}
