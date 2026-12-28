import { CalendarDays, List, Map as MapIcon, Users, Wallet } from "lucide-react";
import { animate } from "motion/mini";
import { Link } from "react-router";
import { lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";

import { canAnimate, EASE } from "@/design-system/motion/tokens";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { CoverageBanner } from "@/design-system/honest-data/CoverageBanner";
import { IssueCallout } from "@/design-system/honest-data/IssueCallout";
import { byConcern } from "@/design-system/honest-data/issues";
import { BudgetView } from "@/features/budget/BudgetView";
import { FeedbackThumbs } from "@/features/feedback/FeedbackThumbs";
import { useRatingScope } from "@/features/feedback/feedback";
import { tripDates } from "@/features/trips/trip-format";
import type { Trip, VersionRead } from "@/lib/api/generated";
import { STILL } from "@/lib/use-media";
import { cn } from "@/lib/utils";

import { BudgetMeter } from "./BudgetMeter";
import { dayAnchor, dayColour } from "./day";
import { DaySection } from "./DaySection";
import { ChangeWholePlan } from "./ChangeWholePlan";
import { type Editing, EditingContext } from "./editing";
import { Arrivals } from "./MovingStop";
import { ReorderProvider } from "./Reorder";

// Leaflet is the biggest thing on the page: it loads in its own chunk, with the map.
const MapPanel = lazy(() => import("./map/MapPanel"));

/** Desktop (§14): the days and the map side by side. Narrower screens switch between them. */
const SPLIT = "(min-width: 1280px)";

function useSplitView(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const query = window.matchMedia(SPLIT);
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    },
    () => window.matchMedia(SPLIT).matches,
    () => false,
  );
}

type View = "itinerary" | "map" | "budget";

const VIEWS: { view: View; label: string; icon: ReactNode }[] = [
  { view: "itinerary", label: "Itinerary", icon: <List /> },
  { view: "map", label: "Map", icon: <MapIcon /> },
  { view: "budget", label: "Budget", icon: <Wallet /> },
];

/**
 * S8's views. Tablet and mobile: Itinerary, Map or Budget, one at a time. Desktop:
 * the days stay on the left, and this picks Map or Budget beside them.
 */
function ViewSwitch({ view, views, onChange }: { view: View; views: View[]; onChange: (view: View) => void }) {
  return (
    <div role="group" aria-label="View" className="inline-flex w-fit max-w-full rounded-full border border-line bg-surface p-1">
      {VIEWS.filter((option) => views.includes(option.view)).map((option) => (
        <button
          key={option.view}
          type="button"
          aria-pressed={view === option.view}
          onClick={() => onChange(option.view)}
          className={cn(
            "inline-flex h-11 items-center gap-1.5 rounded-full px-3 text-small sm:h-9 sm:gap-2 sm:px-4 [&_svg]:size-4",
            view === option.view ? "bg-ink-900 text-paper" : "text-ink-900 hover:bg-accent",
          )}
        >
          <span aria-hidden="true">{option.icon}</span>
          {option.label}
        </button>
      ))}
    </div>
  );
}

function MapSkeleton() {
  return (
    <div role="status" aria-label="Loading the map" className="flex flex-col gap-3">
      <Skeleton className="h-9 w-2/3" />
      <Skeleton className="h-[60vh] min-h-80 w-full" />
    </div>
  );
}

const RING_OFF = "0 0 0 0px rgba(15, 118, 110, 0)";
const RING_ON = "0 0 0 6px rgba(15, 118, 110, 0.35)";

/**
 * Scrolls a stop's card into view and moves focus to it, so a marker click lands
 * somewhere. A ring then comes and goes around the card, so the eye finds the stop the
 * pin stands for (T-405, §14's motion map). With reduced motion the focus ring alone shows it.
 */
function showCard(root: HTMLElement | null, activityId: string) {
  const card = [...(root?.querySelectorAll<HTMLElement>("[data-activity]") ?? [])].find(
    (el) => el.dataset.activity === activityId,
  );
  if (!card) return;
  const still = window.matchMedia(STILL).matches;
  card.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "center" });
  card.focus({ preventScroll: true });
  if (still || !canAnimate()) return;
  const ring = animate(card, { boxShadow: [RING_OFF, RING_ON, RING_OFF] }, { duration: 1.2, ease: EASE });
  const clear = () => card.style.removeProperty("box-shadow");
  void ring.then(clear, clear);
}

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

/** The whole plan's rating (PERS-01), after its days, where ratings are offered. */
function PlanRating() {
  const scope = useRatingScope();
  if (!scope) return null;
  return (
    <section
      aria-labelledby="plan-rating"
      className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4 sm:flex-row sm:items-start sm:justify-between"
    >
      <div>
        <h2 id="plan-rating" className="text-h3 text-ink-900">
          How is this plan?
        </h2>
        <p className="text-small text-ink-600">
          Rate the whole plan, or any stop in it. Once two places of one kind get the same rating, new plans offer
          that kind a little more, or a little less.{" "}
          <Link to="/learned" className="text-primary underline-offset-4 hover:underline">
            What we've learned
          </Link>
        </p>
      </div>
      <FeedbackThumbs
        tripId={scope.tripId}
        target={{ type: "itinerary", id: scope.versionId }}
        subject="this plan"
        className="sm:items-end"
      />
    </section>
  );
}

/**
 * S8 Itinerary workspace (T-127): the header with destination, dates, travellers
 * and budget meter, the day chips, and each day, with the map (T-128) or the
 * Budget view (T-129) beside them on desktop, and a switch between all three on
 * smaller screens. Clicking a marker scrolls to its card. `status` is a slot for
 * the version's pill; S7 adds its review bar below (T-130).
 */
export function ItineraryWorkspace({
  trip,
  version,
  status,
  editing = null,
}: {
  trip: Trip;
  version: VersionRead;
  status?: ReactNode;
  /** The stop controls (T-202), where the version can be changed; null is read-only. */
  editing?: Editing | null;
}) {
  const { name, region, country } = trip.destination;
  const place = [region, country].filter((part) => part && part !== name).join(", ");
  const split = useSplitView();
  const [view, setView] = useState<View>("itinerary");
  const [selected, setSelected] = useState<{ id: string } | null>(null);
  const root = useRef<HTMLDivElement>(null);

  // After the switch back to the itinerary has rendered, so the card can be scrolled to.
  useEffect(() => {
    if (selected) showCard(root.current, selected.id);
  }, [selected]);

  const selectStop = (id: string) => {
    setView("itinerary");
    setSelected({ id }); // a new object each time: clicking the same marker again scrolls again
  };
  // On desktop the days are always shown, so "Itinerary" means the map beside them.
  const shown: View = split && view === "itinerary" ? "map" : view;
  const showDays = split || view === "itinerary";
  const views: View[] = split ? ["map", "budget"] : ["itinerary", "map", "budget"];
  // What the checks found (§14): a day's issues sit in that day, the rest above the days.
  const issues = [...(version.issues ?? [])].sort(byConcern);
  const tripIssues = issues.filter((issue) => issue.day == null);
  const dayList = (
    <Arrivals>
      <div className="flex flex-col gap-10">
        {version.days.map((day) => (
          <DaySection key={day.day} day={day} issues={issues.filter((issue) => issue.day === day.day)} />
        ))}
        <PlanRating />
      </div>
    </Arrivals>
  );
  const viewSwitch = <ViewSwitch view={shown} views={views} onChange={setView} />;

  return (
    <EditingContext.Provider value={editing}>
    <div ref={root} className="flex flex-col gap-6">
      {/* ADR 0071: the trip's title band. Gradient text is display size: 3:1 or more. */}
      <header className="flex flex-col gap-4 rounded-sheet border border-line bg-surface bg-soft-gradient p-6 shadow-sm md:p-8 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-display-sm text-ink-900 md:text-display">
              <span className="text-gradient">{name}</span>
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
        <BudgetMeter budget={version.budget} trip={trip} onDetails={() => setView("budget")} />
      </header>

      {/* §14: a Map-only itinerary says so at the top; prices are unavailable throughout. */}
      {trip.destination.tier === "map_only" && (
        <CoverageBanner tier="map_only" webPrices={Boolean(version.web_rates)} />
      )}

      {!split && viewSwitch}

      <div className="flex flex-col gap-6 xl:grid xl:grid-cols-12 xl:gap-8">
        {/* Hidden, not unmounted, behind another view: a marker click comes back to the same scroll. */}
        <div hidden={!showDays} className="flex flex-col gap-6 xl:col-span-7">
          <DayChips days={version.days.map((d) => d.day)} />
          {editing && <ChangeWholePlan tripId={editing.tripId} />}
          {tripIssues.length > 0 && (
            <ul aria-label="Checks on the whole trip" className="flex flex-col gap-2">
              {tripIssues.map((issue, i) => (
                <li key={i}>
                  <IssueCallout issue={issue} />
                </li>
              ))}
            </ul>
          )}
          {editing ? <ReorderProvider days={version.days} editing={editing}>{dayList}</ReorderProvider> : dayList}
        </div>
        {shown !== "itinerary" && (
          <div className="xl:col-span-5">
            <div className="flex flex-col gap-4 xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)] xl:overflow-y-auto">
              {split && viewSwitch}
              {shown === "map" ? (
                <Suspense fallback={<MapSkeleton />}>
                  <MapPanel version={version} onSelectStop={selectStop} />
                </Suspense>
              ) : (
                <BudgetView version={version} trip={trip} />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
    </EditingContext.Provider>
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
