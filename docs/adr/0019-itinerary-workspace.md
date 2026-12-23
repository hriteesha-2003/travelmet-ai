# ADR 0019: The itinerary workspace and its source badges

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.1–§8.2, §11.4, §14 (travel components, honest-data states),
  §15 S7, S8; ITIN-01, ITIN-09, ITIN-10, ITIN-11; task T-127; ADRs 0016, 0017

## Context

T-127 builds S8, the itinerary workspace. It has a header with the destination,
dates, travellers and a budget meter, then each day with its weather, notes and
Morning, Afternoon and Evening stops. Each stop is an ActivityCard, with a TravelLeg
between stops. Every value carries its source. The check: it renders the golden
fixtures, and there are snapshot tests.

## Decision

### Where it lives

- `features/itinerary/` holds the workspace and its parts: ActivityCard (with
  WhyChip), TravelLeg, WeatherStrip, DaySection (with TimeSlotGroup), day chips,
  BudgetMeter, VersionPill, SourceBadge and ExternalLink.
- **S8** is `/trips/:tripId`. It shows the trip's approved version, or the newest
  one while none is approved (§11.3: "Approve marks the final version").
  - A newer plan under review shows "A new plan is waiting for your review" with a
    link.
  - A plan being made links to its progress (ADR 0018).
  - A trip with no plan offers **Plan this trip**.
  - An approved TripCard links here with **Open itinerary**.
- **S7** is "S8 with a sticky review bar", so the review page (ADR 0017) now
  renders the same workspace. Its day list from T-130 is gone.
- Map (T-128) and Budget (T-129) are not tabs yet. There is no tab that leads to
  nothing; those tasks add them and the desktop split view. T-128 has since added
  the map, the desktop split and an Itinerary / Map switch (ADR 0020).

### Showing a day

- **Stops are grouped by slot, then ordered by start time.** The schema doesn't
  require the version's own order to be by time. One golden fixture lists day 2's
  evening stop before its morning stop.
- `leg_from_previous` means "from the stop before it in the version". When that
  stop isn't the one shown just above, the leg names where it starts ("14 min
  drive from City Palace"), so it is never read as the wrong journey.
- An empty slot says "Nothing planned". It does not say "free time", which would be
  a claim the data doesn't make.
- Day colours come from the §14 palette tokens (`--color-day-n`), next to the day
  number, so colour is never the only signal.

### Source badges (ITIN-01, ITIN-11)

- Every `{value, source}` field shows a SourceBadge: names, durations, costs,
  "why" lines, legs, weather, notes, day titles and the budget total. The golden
  fixture test counts badges against the fields in each fixture.
- **Labels follow the §14 states**, decided by `source.ts` in this order:
  1. *Unavailable*.
  2. Who wrote it: *AI-written* (the Planner), *Your estimate* (the user).
  3. How fresh it is: *Forecast*, *Typical for these dates*.
  4. *Calculated*.
  5. Curated values: *Estimate · Dec 2026* (with the review month).
  6. Otherwise, the provider's name (OpenStreetMap, OSRM, Open-Meteo).
- Each badge has an icon and text; colour is never the only signal. Focus or hover
  shows the full SourceRef: provider, reason, dates, confidence, licence and
  attribution.
- **A missing value is "— Unavailable"**, never a zero. The reason is in the
  badge's tooltip. The API's reason codes are turned into words, for example
  `no_fee_data` → "No entry-fee data for this place".
- A straight-line leg (its distance source is `derived`, with low confidence;
  ADR 0007) says "approximate" (MAP-06).
- T-133 owns the honest-data components. It will add component tests for every
  state, opening the source on tap (Radix tooltips open on hover and focus only),
  ranges, the completeness note, the coverage banner and issue callouts. This
  task built only what S8 needs to be honest now. Done in T-133 (ADR 0022): they
  live in `src/design-system/honest-data/`, and a missing value is now one
  "Unavailable" carrying its own reason.

### External links (ITIN-09)

They open in a new tab with `rel="noopener noreferrer"`. They show a visible
"external site" label. Their accessible name is "OpenStreetMap (external site,
opens in a new tab)".

### The budget meter (header)

- It shows the typical total, with the low–high range when there is one. A meter
  shows the share of the trip's budget, with what is left or how much it goes over.
  The completeness note says how many items have unknown costs.
- With no FX rate, the budget can't be compared (ADR 0016), and the meter says so
  instead of guessing.
- A Map-only plan (budget `null`) shows the cost as unavailable.
- The breakdown is the Budget view (T-129, ADR 0021). Its "See the breakdown" button
  opens it.

### Formatting and snapshots

- Numbers and dates use `navigator.language`, which is the user's language in a
  browser. jsdom always reports `en-US`, so snapshots and text assertions don't
  depend on the developer's own locale. Setting `LANG` through vitest's `test.env`
  was tried and works on Linux, but it doesn't change the default locale on
  Windows.
- Calendar dates (`2027-02-10`) are read as local midnight, so no time zone can
  shift a day.
- Snapshots cover ActivityCard (with a cost, and with an unavailable cost),
  TravelLeg (OSRM and straight line), WeatherStrip (forecast, typical,
  unavailable), DaySection and BudgetMeter. They include the lucide icon paths, so
  an icon upgrade means reviewing and updating them.

### Golden fixtures are shared

`jaipur_proposed.json` and `jaipur_needs_review.json` moved from
`apps/api/tests/fixtures/itinerary/` to `packages/contracts/fixtures/itinerary/`,
next to `trip-validation.json`. The API's schema tests validate them, and the web
tests render them, so the two can't drift apart. `src/test/fixtures.ts` loads them
for web tests.

## Consequences

- The flow works in the browser: plan, then follow, then review on the full
  itinerary, then open the approved itinerary.
- The workspace is the base for T-128 (the map beside the days, ADR 0020), T-129
  (Budget, ADR 0021) and T-133 (callouts, full honest-data states, ADR 0022).
- Every value's badge is a focusable button, about six per stop. That is many tab
  stops. T-133 can reconsider, for example with one source panel per card. T-133
  kept one badge per value (ADR 0022).
- One slow Create Trip test (T-110) runs close to the 5 s default when the bigger
  suite runs in parallel. It now has a 15 s timeout.
- Tests: `apps/web/src/features/itinerary/itinerary.test.tsx` covers:
  - both golden fixtures: every day and slot, every stop's time, duration, cost,
    location and why, the badge count, and external links;
  - honest-data cases;
  - the source labels;
  - the snapshots;
  - the trip page and the TripCard link.
