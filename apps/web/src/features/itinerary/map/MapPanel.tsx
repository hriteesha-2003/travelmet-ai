import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useMemo, useState } from "react";
import { MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";

import { isApproximate } from "@/design-system/honest-data/source";
import { FactValue } from "@/design-system/honest-data/SourceBadge";
import type { VersionRead } from "@/lib/api/generated";
import { km, minutes } from "@/lib/format";
import { useStill } from "@/lib/use-media";
import { cn } from "@/lib/utils";

import { dayBorder, dayColour, dayStroke } from "../day";
import { boundsOf, mapDays, type MapDay, type MapStop } from "./map-data";

/**
 * OpenStreetMap's own tiles: free with attribution, for light use (their tile
 * policy). A busier deployment points this at a tile provider, and its CSP at it.
 */
export const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors';

const MODE_WORD = { walk: "walk", drive: "drive", transit: "by transit", taxi: "taxi" } as const;

/** A numbered pin in the day's colour. Built as an element, so place names are text, never HTML. */
function stopIcon(stop: MapStop, day: number): L.DivIcon {
  const pin = document.createElement("span");
  pin.className = cn(
    "flex size-7 items-center justify-center rounded-full border-[3px] bg-surface text-small font-semibold text-ink-900 shadow-md",
    dayBorder(day),
  );
  pin.setAttribute("aria-hidden", "true");
  pin.textContent = String(stop.number);
  return L.divIcon({ html: pin, className: "travel-stop", iconSize: [28, 28], iconAnchor: [14, 14] });
}

/** Re-fits the view when the day filter changes; the same box never refits. Without
 * motion under reduced motion (T-405). */
function FitTo({ boundsKey, still }: { boundsKey: string; still: boolean }) {
  const map = useMap();
  useEffect(() => {
    map.fitBounds(JSON.parse(boundsKey) as L.LatLngBoundsLiteral, { padding: [32, 32], maxZoom: 15, animate: !still });
  }, [map, boundsKey, still]);
  return null;
}

function DayLayer({ day, onSelectStop }: { day: MapDay; onSelectStop: (id: string) => void }) {
  // One icon per stop for the day's lifetime: a new icon each render would make Leaflet rebuild the pin.
  const icons = useMemo(() => day.stops.map((stop) => stopIcon(stop, day.day)), [day]);
  return (
    <>
      {day.line && (
        <Polyline
          positions={day.line.positions}
          // A class, not pathOptions: Leaflet reads className only when it creates the path.
          className={cn("travel-route", dayStroke(day.day))}
          pathOptions={{
            weight: 4,
            opacity: 0.85,
            dashArray: day.line.approximate ? "6 8" : undefined,
          }}
        >
          {day.line.approximate ? (
            // MAP-06: a straight line says so on the map itself, not only in the legend.
            <Tooltip permanent direction="center" className="travel-route-label">
              Day {day.day} · approximate
            </Tooltip>
          ) : (
            <Tooltip sticky>Day {day.day} route</Tooltip>
          )}
        </Polyline>
      )}
      {day.stops.map((stop, i) => (
        <Marker
          key={stop.id}
          position={[stop.lat, stop.lon]}
          icon={icons[i]!}
          // Leaflet makes keyboard markers tabbable with role="button"; the title is their name.
          title={`Day ${day.day}, stop ${stop.number}: ${stop.name}`}
          keyboard
          eventHandlers={{
            click: () => onSelectStop(stop.id),
            // Leaflet only answers Enter on markers with a popup; a button takes Enter and Space.
            keydown: (e: L.LeafletKeyboardEvent) => {
              if (e.originalEvent.key !== "Enter" && e.originalEvent.key !== " ") return;
              e.originalEvent.preventDefault();
              onSelectStop(stop.id);
            },
          }}
        />
      ))}
    </>
  );
}

/** Each leg's time and distance for the days shown (MAP-02), with their sources. */
function LegList({ days }: { days: MapDay[] }) {
  const withLegs = days.filter((d) => d.legs.length > 0);
  if (withLegs.length === 0) return null;
  return (
    <section aria-label="Legs" className="flex flex-col gap-3 text-small text-ink-900">
      {withLegs.map((day) => (
        <div key={day.day}>
          <h3 className="mb-1 flex items-center gap-2 text-caption font-medium text-ink-600">
            <span aria-hidden="true" className="size-2.5 rounded-full" style={{ backgroundColor: dayColour(day.day) }} />
            Day {day.day}
          </h3>
          <ul className="flex flex-col gap-1">
            {day.legs.map(({ from, to, leg }) => (
              <li key={`${from}-${to}`} className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                <span>
                  {from} → {to}:
                </span>
                <FactValue fact={leg.min}>{(value) => <span className="tabular">{minutes(value)}</span>}</FactValue>
                <span>{MODE_WORD[leg.mode]}</span>
                <span aria-hidden="true" className="text-ink-600">
                  ·
                </span>
                <FactValue fact={leg.km}>{(value) => <span className="tabular">{km(value)}</span>}</FactValue>
                {isApproximate(leg.km.source) && <span className="text-caption text-ink-600">approximate</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

/**
 * The map (T-128): numbered stops in each day's colour (MAP-01), route lines and a
 * day filter (MAP-02), dashed straight lines where there is no road geometry
 * (MAP-06), and OpenStreetMap's attribution, always on (MAP-05). Selecting a stop
 * asks the workspace to scroll to its card.
 */
export default function MapPanel({
  version,
  onSelectStop,
}: {
  version: Pick<VersionRead, "days">;
  onSelectStop: (activityId: string) => void;
}) {
  const days = useMemo(() => mapDays(version), [version]);
  const [only, setOnly] = useState<number | null>(null);
  const shown = only === null ? days : days.filter((d) => d.day === only);
  const bounds = boundsOf(shown) ?? boundsOf(days);
  const approximate = shown.some((d) => d.line?.approximate);
  const still = useStill();

  return (
    <section aria-label="Map" className="flex flex-col gap-3">
      <div role="group" aria-label="Show on the map" className="flex flex-wrap gap-2">
        {[null, ...days.map((d) => d.day)].map((day) => (
          <button
            key={day ?? "all"}
            type="button"
            aria-pressed={only === day}
            onClick={() => setOnly(day)}
            className={cn(
              "inline-flex h-11 items-center gap-2 rounded-full border px-4 text-small sm:h-9",
              only === day ? "border-ink-900 bg-ink-900 text-paper" : "border-line bg-surface text-ink-900 hover:bg-accent",
            )}
          >
            {day !== null && (
              <span aria-hidden="true" className="size-2.5 rounded-full" style={{ backgroundColor: dayColour(day) }} />
            )}
            {day === null ? "All days" : `Day ${day}`}
          </button>
        ))}
      </div>

      {bounds ? (
        <div className="h-[60vh] min-h-80 overflow-hidden rounded-card border border-line xl:h-[calc(100vh-12rem)]">
          <MapContainer
            bounds={bounds}
            scrollWheelZoom={false}
            // Leaflet's own motion, off under reduced motion like everything else (T-405).
            zoomAnimation={!still}
            fadeAnimation={!still}
            markerZoomAnimation={!still}
            className="size-full"
          >
            <TileLayer url={TILE_URL} attribution={ATTRIBUTION} />
            <FitTo boundsKey={JSON.stringify(bounds)} still={still} />
            {shown.map((day) => (
              <DayLayer key={day.day} day={day} onSelectStop={onSelectStop} />
            ))}
          </MapContainer>
        </div>
      ) : (
        <p className="rounded-card border border-line bg-surface p-6 text-small text-ink-600">
          No places to show on the map.
        </p>
      )}

      <ul aria-label="Map legend" className="flex flex-wrap gap-x-5 gap-y-1 text-caption text-ink-600">
        <li className="flex items-center gap-2">
          <span aria-hidden="true" className="w-6 border-t-4 border-ink-600" />
          route
        </li>
        {approximate && (
          <li className="flex items-center gap-2">
            <span aria-hidden="true" className="w-6 border-t-4 border-dashed border-ink-600" />
            approximate (straight line)
          </li>
        )}
      </ul>

      <LegList days={shown} />
    </section>
  );
}
