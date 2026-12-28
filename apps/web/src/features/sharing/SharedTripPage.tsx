import { CalendarDays, Map as MapIcon, Users } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { Link, useParams } from "react-router";

import { CoverageBanner } from "@/design-system/honest-data/CoverageBanner";
import { EstimateOwner } from "@/design-system/honest-data/owner";
import { Button, buttonVariants } from "@/design-system/primitives/button";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { ErrorState } from "@/design-system/primitives/states";
import { useAuth } from "@/features/auth/auth-context";
import { TripCost } from "@/features/budget/BudgetView";
import { DaySection } from "@/features/itinerary/DaySection";
import { WorkspaceSkeleton } from "@/features/itinerary/ItineraryWorkspace";
import { SiteFooter, SiteHeader } from "@/features/landing/SiteChrome";
import { tripDates } from "@/features/trips/trip-format";
import { ApiError } from "@/lib/api/client";
import type { SharedPlan } from "@/lib/api/generated";
import { fullDate } from "@/lib/format";
import { STILL, useMedia } from "@/lib/use-media";

import { useSharedTrip } from "./share";

const MapPanel = lazy(() => import("@/features/itinerary/map/MapPanel"));

const SPLIT = "(min-width: 1280px)";

/** A marker was clicked: its stop's card, scrolled to and focused. */
function showStop(id: string) {
  const card = document.querySelector<HTMLElement>(`[data-activity="${id}"]`);
  if (!card) return;
  const still = window.matchMedia(STILL).matches;
  card.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "center" });
  card.focus({ preventScroll: true });
}

/** S13's call to action: a stranger signs up, a traveller plans another trip. */
function PlanYourOwn() {
  const { state } = useAuth();
  return (
    <section
      aria-labelledby="plan-your-own"
      className="flex flex-col items-start gap-3 rounded-card border border-line bg-brand-50 p-6"
    >
      <h2 id="plan-your-own" className="font-display text-h2 text-ink-900">
        Want a trip like this?
      </h2>
      <p className="text-body text-ink-900">
        Travelmet plans 1 to 7 days from real place, route, weather and price data, and shows where every fact came
        from.
      </p>
      <Link to={state.status === "authenticated" ? "/trips/new" : "/register"} className={buttonVariants()}>
        Plan your own
      </Link>
    </section>
  );
}

/**
 * The plan as its owner approved it, for anyone with the link: S8 without its
 * controls. Each stop's note and the owner's budget aren't sent; what the checks
 * found isn't either, as their messages can name the budget (ADR 0065).
 */
function SharedTrip({ shared }: { shared: SharedPlan }) {
  const { name, region, country } = shared.destination;
  const place = [region, country].filter((part) => part && part !== name).join(", ");
  const split = useMedia(SPLIT);
  const [mapOpen, setMapOpen] = useState(false);
  const map = (
    <Suspense fallback={<Skeleton className="h-80 w-full" />}>
      <MapPanel version={{ days: shared.plan }} onSelectStop={showStop} />
    </Suspense>
  );
  const cost = <TripCost cost={shared.cost} fx={shared.fx} travellers={shared.travellers} />;

  return (
    <EstimateOwner.Provider value="theirs">
      <div className="flex flex-col gap-8">
        <header className="flex flex-col gap-1">
          <p className="text-small font-medium text-brand-600">A shared trip · read-only</p>
          <h1 className="font-display text-display-sm text-ink-900 md:text-display">{name}</h1>
          {place && <p className="text-body text-ink-600">{place}</p>}
          <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-small text-ink-900">
            <li className="flex items-center gap-1.5">
              <CalendarDays aria-hidden="true" className="size-4 text-ink-600" />
              <span className="tabular">{tripDates(shared)}</span>
              <span className="text-ink-600">
                · {shared.days} {shared.days === 1 ? "day" : "days"}
              </span>
            </li>
            <li className="flex items-center gap-1.5">
              <Users aria-hidden="true" className="size-4 text-ink-600" />
              {shared.travellers} {shared.travellers === 1 ? "traveller" : "travellers"}
            </li>
          </ul>
        </header>

        {shared.destination.tier === "map_only" && (
          <CoverageBanner
            tier="map_only"
            webPrices={Boolean(
              shared.cost?.lines.some((line) => line.amount.source.inputs?.some((ref) => ref.type === "web")),
            )}
          />
        )}

        <div className="flex flex-col gap-8 xl:grid xl:grid-cols-12">
          <div className="flex flex-col gap-10 xl:col-span-7">
            {!split && (
              <div className="flex flex-col gap-4">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  className="self-start"
                  aria-expanded={mapOpen}
                  onClick={() => setMapOpen((shown) => !shown)}
                >
                  <MapIcon aria-hidden="true" />
                  {mapOpen ? "Hide the map" : "Show the map"}
                </Button>
                {mapOpen && map}
              </div>
            )}
            {shared.plan.map((day) => (
              <DaySection key={day.day} day={day} />
            ))}
            {!split && cost}
          </div>
          {split && (
            <aside aria-label="Map and costs" className="xl:col-span-5">
              <div className="flex flex-col gap-8 xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)] xl:overflow-y-auto">
                {map}
                {cost}
              </div>
            </aside>
          )}
        </div>

        <PlanYourOwn />
        <p className="text-caption text-ink-600">
          Shared on {fullDate(shared.shared_at)}. Opening times and prices can change: check what matters to you before
          you go.
        </p>
      </div>
    </EstimateOwner.Provider>
  );
}

/**
 * S13 (UC-10, ITIN-07, T-408): a trip someone shared, read-only and without signing
 * in. Every link that leads nowhere (stopped, deleted, mistyped) looks the same.
 */
export function SharedTripPage() {
  const { token = "" } = useParams();
  const shared = useSharedTrip(token);

  let body;
  if (shared.error) {
    const gone = shared.error instanceof ApiError && shared.error.status === 404;
    body = (
      <ErrorState
        title={gone ? "This link doesn't work" : "We couldn't load this trip"}
        description={
          gone
            ? "Its owner may have stopped sharing the trip, or the link was copied only in part."
            : "Please try again in a moment."
        }
        requestId={!gone && shared.error instanceof ApiError ? shared.error.requestId : null}
      />
    );
  } else if (!shared.data) {
    body = <WorkspaceSkeleton />;
  } else {
    body = <SharedTrip shared={shared.data} />;
  }

  return (
    <div className="flex min-h-screen flex-col">
      {/* React puts this in <head>. A link is for the people it was sent to, not for search engines. */}
      <meta name="robots" content="noindex, nofollow" />
      <SiteHeader />
      <main id="main" className="outline-none mx-auto w-full max-w-3xl flex-1 px-6 pb-16 pt-6 xl:max-w-7xl">
        {body}
      </main>
      <SiteFooter />
    </div>
  );
}
