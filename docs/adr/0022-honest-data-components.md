# ADR 0022: Honest-data components in the design system

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.7 (coverage tiers), §10.4 (checks), §14 ("Honest-data
  states"), §15 S5, S7, S8; ITIN-11; task T-133; ADRs 0019, 0020, 0021

## Context

§14 says the honest-data components "carry the product's central promise, so they
are P0 and part of the design system, not afterthoughts". T-133 builds them:
SourceBadge, the unavailable value, the range value, the completeness note, the
coverage banner and the issue callout. Its check is a component test for every
state.

Some of them already existed, made for the screens that needed them first. Each
had a gap:
- **The pieces were scattered.** SourceBadge and its labels lived in
  `features/itinerary`, the coverage copy in `features/destinations`, and ranges
  and completeness notes were written out by hand in three places.
- **Sources couldn't be read on a phone.** Radix tooltips open on hover and focus,
  never on a tap (ADR 0019 left this to T-133).
- **A missing value said "Unavailable" twice:** "— Unavailable", then an
  "Unavailable" badge beside it.
- **Critic issues were invisible on a proposed plan.** They only appeared in the
  review bar of a `needs_review` one, as plain text. The golden proposed plan has a
  "no dinner on day 2" warning that nobody saw.
- **An Insufficient trip said only "No plan yet".** It gave no reason and no
  alternative, although §8.7 asks for "an explanation and a list of supported
  destinations". That list only reached the browser inside the generate error, and
  the page hides the Plan button for these trips.

## Decision

### One home: `src/design-system/honest-data/`

- **`source.ts`, `SourceBadge.tsx`, `coverage.ts`, `CoverageBadge.tsx` and
  `badge-variant.ts` moved here with `git mv`**, so their history follows them.
  New files sit beside them: `RangeValue`, `CompletenessNote`, `CoverageBanner`,
  `IssueCallout` and `issues.ts`.
- **The formatters (`money`, `minutes`, dates) moved to `src/lib/format.ts`.** The
  design system must not import from a feature.
- **`examples.ts` holds one example of every state.** The styleguide shows them in
  a new "Honest-data states" section, and the component tests go through them, so
  a state can't be added to one and forgotten in the other.

### The components

- **SourceBadge: all eight §14 states.**
  - The states: the provider's name, *Estimate · month*, *Forecast*, *Typical for
    these dates*, *Calculated*, *Your estimate*, *AI-written* and *Unavailable*.
  - Each has an icon and words.
  - Hover, focus or tap shows the full SourceRef. A click opens the tooltip, so a
    tap works; Escape or a tap elsewhere closes it.
- **Unavailable value: one element.**
  - It shows "— Unavailable" in ink-600, never a zero.
  - Its accessible name carries the reason ("Unavailable: No entry-fee data for
    this place"), and its own tooltip shows the reason and source on hover, focus
    or tap.
  - `FactValue` uses it alone when there is no value, so "Unavailable" is no
    longer said twice. Without a SourceRef (Map-only budget) it is plain text.
- **Range value:**
  - The typical amount in tabular figures, with low–high in smaller secondary
    text. It reads "range … to …" to a screen reader.
  - There are three sizes (inline, h3, display) and a stacked layout.
  - Each amount keeps `data-minor` (ADR 0021).
  - Used by stop costs, the header's meter, the Budget view's total and each
    budget line.
- **Completeness note:** "2 items have unknown costs", the same words under every
  budget total, and nothing when everything is priced. The Budget view's ", not
  included" was dropped for sameness; its legend says unknown items aren't counted.
- **Coverage banner:** for Curated, Map-only, Insufficient and Not curated.
  - It shows the tier badge, its meaning and an optional detail line (the OSM
    counts).
  - An Insufficient banner names the fully supported destinations when it is given
    them.
  - Shown when a trip is created (it replaces the destination picker's note) and
    at the top of a Map-only itinerary (§14). It also explains an Insufficient
    trip's page.
- **Issue callout:**
  - Coral for critical, amber for a warning, sky for an info note, with the
    severity in words too.
  - It names the check in plain words (`meal_period` → "Meals") and the affected
    day.
  - `byConcern` orders issues worst first, then by day, trip-wide ones before a
    day's.

### Where the callouts go

- **A day's issues sit in that day,** under its heading, without repeating the day.
- **Trip-wide issues** (such as the budget) sit above the days.
- **Every version shows them:** proposed, needs review and approved. A plan's
  known weak points are part of the plan.
- **The `needs_review` panel in the review bar lists the same issues as callouts.**
  It is what "I understand these issues" acknowledges, so the issues show there and
  in their days.

### Supported destinations: `GET /api/v1/destinations/supported`

- **A new read-only, signed-in endpoint returns the curated destinations**
  (`SupportedDestination`: slug, name, country).
  - It reuses `coverage.supported`, which the generate endpoint's
    `coverage_insufficient` error already used.
  - The data isn't user-owned, so it takes no `user_id`.
- **The trip page of an Insufficient trip with no plan shows the banner with this
  list** above "No plan yet".

### Kept as it was

- **Every badge is still its own tab stop** (ADR 0019 raised this).
  - A keyboard user reaches each value's source the same way a pointer user does.
  - Losing the doubled Unavailable removes some stops.
  - A per-card source panel would hide sources behind one more step. It isn't
    done; revisit if testing with users shows the tab order is a burden.

## Consequences

- One look and one set of words for every honest-data state, in one place, shown
  in the styleguide and tested state by state:
  - `honest-data.test.tsx`: 32 tests;
  - `honest-states.test.tsx`: where the workspace and the trip page use them.
- Proposed plans now show their warnings. The golden proposed plan shows "Warning ·
  Meals" on day 2.
- Snapshots changed:
  - the Unavailable badge is gone;
  - ranges gained their screen-reader words;
  - the badge class order changed (same classes).
- Tests that looked for a "Source: Unavailable" badge on a missing value now look
  for "Unavailable: <reason>". The ITIN-11 count test counts sources and
  unavailable states together.
