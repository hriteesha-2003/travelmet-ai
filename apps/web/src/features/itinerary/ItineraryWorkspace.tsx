import { CalendarDays, Users } from "lucide-react";
import type { ReactNode } from "react";

import { Skeleton } from "@/design-system/primitives/skeleton";
import { tripDates } from "@/features/trips/trip-format";
import type { Trip, VersionRead } from "@/lib/api/generated";

import { BudgetMeter } from "./BudgetMeter";
import { dayAnchor, dayColour } from "./day";
import { DaySection } from "./DaySection";

/** Sticky day chips (S8): jump to a day; the dot is the day's map colour. */
function DayChips({ days }: { days: number[] }) {
  return (
    <nav aria-label="Days" className="sticky top-0 z-10 -mx-6 border-b border-line bg-paper/95 px-6 py-3 backdrop-blur">
      <ul className="flex gap-2 overflow-x-auto">
        {days.map((day) => (
          <li key={day}>
            <a
              href={`#${dayAnchor(day)}`}
              className="inline-flex h-11 items-center gap-2 rounded-full border border-line bg-surface px-4 text-small text-ink-900 hover:bg-accent sm:h-9"
            >
              <span aria-hidden="true" className="size-2.5 rounded-full" style={{ backgroundColor: dayColour(day) }} />
              Day {day}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/**
 * S8 Itinerary workspace (T-127): the header with destination, dates, travellers
 * and budget meter, the day chips, and each day. `status` is a slot for the
 * version's pill; S7 adds its review bar below (T-130). The Map (T-128) and the
 * Budget view (T-129) join it later.
 */
export function ItineraryWorkspace({
  trip,
  version,
  status,
}: {
  trip: Trip;
  version: VersionRead;
  status?: ReactNode;
}) {
  const { name, region, country } = trip.destination;
  const place = [region, country].filter((part) => part && part !== name).join(", ");
  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-display-sm text-ink-900 md:text-display">
              {name}
            </h1>
            {status}
          </div>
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
        </div>
        <BudgetMeter budget={version.budget} trip={trip} />
      </header>

      <DayChips days={version.days.map((d) => d.day)} />

      <div className="flex flex-col gap-10">
        {version.days.map((day) => (
          <DaySection key={day.day} day={day} />
        ))}
      </div>
    </div>
  );
}

/** Loading (§15 states): the workspace's own shape, never a spinner alone. */
export function WorkspaceSkeleton() {
  return (
    <div role="status" aria-label="Loading the itinerary" className="flex flex-col gap-6">
      <Skeleton className="h-14 w-2/3" />
      <Skeleton className="h-4 w-1/3" />
      {[1, 2, 3].map((n) => (
        <div key={n} className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4">
          <Skeleton className="h-6 w-1/4" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ))}
    </div>
  );
}
