import type { Day, Leg, SourceRef, VersionRead } from "@/lib/api/generated";

import { stopsOf } from "../day";

export interface MapStop {
  id: string;
  name: string;
  lat: number;
  lon: number;
  /** 1, 2, 3… within the day, in the order the day shows them. */
  number: number;
}

export interface MapLine {
  /** [lat, lon] pairs, as Leaflet wants them. */
  positions: [number, number][];
  /** No road geometry: a straight line, drawn dashed and labelled (MAP-06). */
  approximate: boolean;
  source: SourceRef | null;
}

export interface MapLeg {
  from: string;
  to: string;
  leg: Leg;
}

export interface MapDay {
  day: number;
  stops: MapStop[];
  line: MapLine | null;
  legs: MapLeg[];
}

const nameOf = (stop: Day["slots"][number]) => stop.place.name.value ?? "Unnamed place";

/**
 * What the map draws for one day (MAP-01, MAP-02, MAP-06): numbered stops, the
 * route line, and each leg's distance and time. The route is OSRM's geometry
 * when the version has it; otherwise a straight line through the stops, which is
 * marked approximate rather than passed off as a road.
 */
export function mapDay(day: Day): MapDay {
  const ordered = stopsOf(day);
  const stops = ordered.map(({ activity }, i) => ({
    id: activity.id,
    name: nameOf(activity),
    lat: activity.place.lat,
    lon: activity.place.lon,
    number: i + 1,
  }));

  let line: MapLine | null = null;
  if (day.route && day.route.coordinates.length >= 2) {
    line = {
      positions: day.route.coordinates.map(([lon, lat]) => [lat, lon]), // GeoJSON is [lon, lat]
      approximate: day.route.approximate,
      source: day.route.source,
    };
  } else if (stops.length >= 2) {
    line = { positions: stops.map((s) => [s.lat, s.lon]), approximate: true, source: null };
  }

  const legs: MapLeg[] = [];
  for (const { activity } of ordered) {
    const leg = activity.leg_from_previous;
    if (!leg) continue;
    // A leg runs from the stop before it in the version's own order (see stopsOf).
    const previous = day.slots[day.slots.indexOf(activity) - 1];
    legs.push({ from: previous ? nameOf(previous) : "the previous stop", to: nameOf(activity), leg });
  }
  return { day: day.day, stops, line, legs };
}

export const mapDays = (version: Pick<VersionRead, "days">): MapDay[] => version.days.map(mapDay);

/** [[south, west], [north, east]] around the stops and lines, or null with nothing to show. */
export function boundsOf(days: MapDay[]): [[number, number], [number, number]] | null {
  const points = days.flatMap((d) => [...d.stops.map((s): [number, number] => [s.lat, s.lon]), ...(d.line?.positions ?? [])]);
  if (points.length === 0) return null;
  const lats = points.map(([lat]) => lat);
  const lons = points.map(([, lon]) => lon);
  return [
    [Math.min(...lats), Math.min(...lons)],
    [Math.max(...lats), Math.max(...lons)],
  ];
}
