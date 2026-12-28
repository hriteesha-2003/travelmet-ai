import { CalendarCheck, ClipboardCheck, History, Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { EmptyState, ErrorState } from "@/design-system/primitives/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/design-system/primitives/tabs";
import { useIsDemo } from "@/features/auth/auth-context";
import { ApiError } from "@/lib/api/client";

import { TripCard } from "./TripCard";
import { GROUPS, type TripGroup, useTrips } from "./useTrips";

/** Launch destinations (§8.6), offered as starting points when there are no trips yet. */
const SUGGESTIONS = ["Kolkata", "Jaipur", "Singapore"];

function Loading() {
  return (
    <div role="status" aria-label="Loading trips" className="flex flex-col gap-4">
      {[0, 1].map((i) => (
        <div key={i} className="flex flex-col gap-3 rounded-card border border-line bg-surface p-5">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-4 w-64" />
          <Skeleton className="h-5 w-24" />
        </div>
      ))}
    </div>
  );
}

function Empty({ group }: { group: TripGroup }) {
  const demo = useIsDemo();
  if (demo) {
    // The demo's trips are seeded (T-131); it can't plan one of its own.
    return (
      <EmptyState
        icon={<CalendarCheck aria-hidden="true" />}
        title="No demo trips here"
        description="The demo's trips are in another tab, or haven't been loaded on this server yet."
      />
    );
  }
  if (group === "in_review") {
    return (
      <EmptyState
        icon={<ClipboardCheck aria-hidden="true" />}
        title="Nothing to review"
        description="When a plan is ready, it waits here for you to approve it."
      />
    );
  }
  if (group === "past") {
    return (
      <EmptyState
        icon={<History aria-hidden="true" />}
        title="No past trips yet"
        description="Trips move here after their last day."
      />
    );
  }
  return (
    <EmptyState
      icon={<CalendarCheck aria-hidden="true" />}
      title="No upcoming trips"
      description="Plan your first trip. Saved trips appear here until their last day."
      action={
        <div className="flex flex-col items-center gap-3">
          <Button asChild>
            <Link to="/trips/new">
              <Plus aria-hidden="true" />
              Plan your first trip
            </Link>
          </Button>
          <p className="text-small text-ink-600">
            Ideas:{" "}
            {SUGGESTIONS.map((name, i) => (
              <span key={name}>
                {i > 0 && " · "}
                <Link className="text-ink-900 underline underline-offset-2" to={`/trips/new?destination=${name}`}>
                  {name}
                </Link>
              </span>
            ))}
          </p>
        </div>
      }
    />
  );
}

/** One group's trips, a page at a time: a dashboard tab, and S11's travel history (PREF-05). */
export function TripGroupList({ group }: { group: TripGroup }) {
  const trips = useTrips(group);

  if (trips.isPending) return <Loading />;
  if (trips.isError) {
    const requestId = trips.error instanceof ApiError ? trips.error.requestId : null;
    return (
      <ErrorState
        title="Your trips couldn't be loaded"
        description={trips.error.message}
        requestId={requestId}
        action={
          <Button variant="secondary" onClick={() => trips.refetch()}>
            Try again
          </Button>
        }
      />
    );
  }

  const items = trips.data.pages.flatMap((page) => page.items);
  if (items.length === 0) return <Empty group={group} />;

  return (
    <div className="flex flex-col gap-4">
      <ul className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {items.map((trip) => (
          <li key={trip.id}>
            <TripCard trip={trip} />
          </li>
        ))}
      </ul>
      {trips.hasNextPage && (
        <Button
          variant="secondary"
          className="self-center"
          loading={trips.isFetchingNextPage}
          onClick={() => trips.fetchNextPage()}
        >
          Show more trips
        </Button>
      )}
    </div>
  );
}

/**
 * S4's trip list (T-111, TRIP-04): Upcoming, In review and Past, each loaded only when
 * its tab is opened and a page at a time.
 */
export function TripList() {
  const [group, setGroup] = useState<TripGroup>("upcoming");
  return (
    <Tabs value={group} onValueChange={(g) => setGroup(g as TripGroup)} className="flex flex-col gap-4">
      <TabsList aria-label="Trips">
        {GROUPS.map((g) => (
          <TabsTrigger key={g.value} value={g.value}>
            {g.label}
          </TabsTrigger>
        ))}
      </TabsList>
      {GROUPS.map((g) => (
        <TabsContent key={g.value} value={g.value}>
          {group === g.value && <TripGroupList group={g.value} />}
        </TabsContent>
      ))}
    </Tabs>
  );
}
