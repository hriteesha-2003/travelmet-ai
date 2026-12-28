# ADR 0020: The map panel

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §7 (frontend stack), §8.2 (DayRoute, Leg), §14 (day palette,
  responsive layout), §15 S8, §16 (security headers), Appendix (OSRM fallback);
  MAP-01, MAP-02, MAP-05, MAP-06, DATA-04; task T-128; ADR 0019

## Context

T-128 adds the map to the itinerary workspace (ADR 0019). It needs numbered markers
in one colour per day (MAP-01), a day filter and each leg's distance and time
(MAP-02), and OpenStreetMap's attribution, always visible (MAP-05). Where there is no
route geometry, it draws a dashed straight line labelled "approximate" (MAP-06). The
task's check: a marker click scrolls to the stop's card, and the attribution is
visible.

A version's `day.route` holds OSRM's geometry for the day as GeoJSON `[lon, lat]`
pairs, with `approximate` and a source. It is `null` when OSRM gave no geometry.
Every day in the golden fixtures is `null`. Each stop's `leg_from_previous` carries
the leg's distance and time, each with its own source.

## Decision

### Dependencies

- **Leaflet 1.9 and react-leaflet 5**, with `@types/leaflet` for development. §7
  names react-leaflet, and Leaflet with OSM tiles needs no paid key. Both were
  added with the project owner's approval, as CLAUDE.md requires.
- **The map loads in its own chunk** (`React.lazy`), about 159 kB (47 kB gzipped)
  plus 15 kB of CSS. The rest of the app doesn't load it.

### Tiles and attribution

- **Tiles come from `https://tile.openstreetmap.org`**, OpenStreetMap's own
  servers. Their tile policy allows light use with attribution. A busier
  deployment should point `TILE_URL` in `MapPanel.tsx` at a tile provider.
- **The attribution is Leaflet's attribution control:** "© OpenStreetMap
  contributors", linking to openstreetmap.org/copyright. It sits in the map's
  corner at every size, and nothing hides it.
- **No CSP is set yet.** The web host's `nginx.conf` sends none. When T-412 adds the
  §16 security headers, `img-src` must allow `https://tile.openstreetmap.org`, or
  the map shows no tiles.

### Markers

- **A numbered pin per stop, ringed in its day's colour.** Stops are numbered in
  the order the day shows them: by slot, then start time, as in `stopsOf`
  (ADR 0019). So stop 1 on the map is the first card of the day.
- **Pins are built as DOM elements, with `textContent`.** No place name becomes
  HTML.
- **Day colours are written out as `stroke-day-n` and `border-day-n` classes in
  `day.ts`.** Leaflet writes SVG attributes and marker HTML, where a
  `var(--color-day-n)` style is awkward. Tailwind only generates classes it finds
  written out in the source, so they are listed in full.
- **Markers are buttons.** With `keyboard: true`, Leaflet gives each pin
  `role="button"` and makes it tabbable. Its title, "Day 2, stop 1: Hawa Mahal",
  is its accessible name. Leaflet only answers Enter on markers that have a popup,
  so a keydown handler takes Enter and Space.

### Lines

- **OSRM's geometry is drawn as it is:** solid, or dashed if the route says
  `approximate`.
- **With no geometry, the map draws a dashed straight line through the stops**, in
  the order they're shown. It is labelled on the map itself, "Day 1 ·
  approximate", and the legend adds "approximate (straight line)" (MAP-06). The
  line is a drawing, not a fact, so it has no source and never pretends to be a
  road.

### Legs

- **A list below the map gives each leg's time and distance** for the days shown
  (MAP-02). An example: "City Palace → Hawa Mahal: 14 min drive · 4.2 km", with a
  source badge on each value. A straight-line distance also says "approximate".
- **A list, not a popup on each line.** The geometry is per day, not per leg. A
  list also reads without a pointer and with a screen reader.
- **A leg names its start from the version's own order**, as TravelLeg does
  (ADR 0019).

### Day filter

- **"All days" and one button per day**, with `aria-pressed`. Choosing one shows
  only that day's pins, line and legs, and refits the view.

### Layout

- **Desktop (≥ 1280 px, §14):** a 12-column grid, with the days in 7 columns and the
  map in 5. The map is sticky. The page container widens to `max-w-7xl` at that
  size, on both the trip page and the review page.
- **Narrower screens:** an Itinerary / Map switch, two toggle buttons with
  `aria-pressed`. It isn't ARIA tabs, because on desktop both panels show at once.
  The Budget view joins the switch in T-129 (ADR 0021): Itinerary · Map · Budget on
  smaller screens, and Map · Budget beside the days on desktop.
- **The map mounts only while it is shown.** A Leaflet map in a hidden container
  would need resizing when it appears. The days stay mounted, just hidden, so their
  scroll position survives.

### Marker click

- **The workspace switches back to the itinerary if needed**, scrolls the card into
  view and moves focus to it. Cards take `tabIndex={-1}` and show a focus ring. The
  scroll is smooth unless the user prefers reduced motion.
- **The reverse, a card highlighting its marker (MAP-03), is P1** and isn't done.

## Testing

- No tiles load in jsdom. Leaflet still builds its panes, markers and attribution.
- **Leaflet decides at import whether it can draw SVG**, by checking for
  `createSVGRect`. jsdom lacks it, so `src/test/setup.ts` adds a stand-in;
  otherwise lines have no renderer.
- **react-leaflet passes `pathOptions` to `setStyle`, which ignores `className`.**
  The route class is a prop on `<Polyline>` itself.
- **The tests use `fireEvent`.** `@testing-library/user-event` isn't a dependency.
- They cover:
  - pin numbers, names and day colours;
  - the attribution and its link;
  - dashed, labelled fallback lines and a solid OSRM line;
  - the day filter;
  - the leg list and its sources;
  - click, Enter and Space;
  - the desktop split;
  - the task's check, where a marker click in the workspace scrolls to the card
    and focuses it.

## Consequences

- The workspace now has its map: on the right on desktop, behind a switch on
  smaller screens.
- Until versions carry OSRM geometry, every line is a dashed "approximate" one.
  That is the honest picture of the data.
- Tiles depend on OpenStreetMap's servers. Production traffic needs a tile provider
  and the matching CSP entry (T-412).
- `npm audit` reports 3 moderate advisories in `semver`, from other packages. None
  comes from the map packages.
