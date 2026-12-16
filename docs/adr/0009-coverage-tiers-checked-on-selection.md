# ADR 0009: Coverage tiers, checked when a place is picked

- Status: accepted (2026-12-16), T-134
- Relates to: TRIP-03, TRIP-08, §8.7, §9.2, §15 (`coverage_insufficient`), E16–E18, AC-11, ADR 0006

## Context

§8.7 sets three tiers: Curated (a curated dataset), Map-only (at least 15 attractions and
15 food places in OSM within the search radius), Insufficient (fewer). The tier must be
shown before submit (TRIP-08). Insufficient trips can be saved, but generation is refused
with an explanation and the supported destinations.

Counting OSM places takes one Overpass query (ADR 0006): about 15 s, and the public
instances were overloaded for much of the day this was built. One query per autocomplete
suggestion is out of the question, and saving a trip must not wait on Overpass.

## Decision

- **Search** (T-108) still marks only Curated; other suggestions show "Not curated".
- **On selection** the web app calls `GET /api/v1/destinations/coverage?lat&lon&country_code`
  once. It returns the tier and the counts behind it (`counts.attractions`, `counts.food`,
  `radius_m`, `retrieved_at`, an `osm` source). The Overpass answer is cached for 7 days
  and is the same entry the planner's research step reads later, so the check also
  warms the cache for generation (E19). The form shows "Checking map coverage…", then
  the tier, its meaning and the counts ("194 sights and 230 places to eat on
  OpenStreetMap within 10 km").
- **On save** (`POST /trips`) the server works out the tier itself from the **cache
  only**: Curated, Map-only or Insufficient from cached counts, otherwise `unchecked`.
  A client cannot claim a tier, and a busy Overpass never holds up saving.
- **`unchecked`** means the counts could not be read. It is never a guess. Generation is
  allowed and its research step re-checks the counts, failing `places_unavailable` if
  they are still missing or below the minimums (§9.2).
- **What each tier allows** lives in one table (`coverage.RULES`): curated → plan with
  costs; map_only → plan, costs unavailable; insufficient → no plan; unchecked → plan,
  costs unavailable, re-checked in research.
- **Refusal**: `ensure_can_generate(tier, supported)` raises 409 `coverage_insufficient`
  with a plain message and `details.supported` (the curated destinations, empty until
  T-116). `POST /trips/{id}/generate` (M1b) calls it first.
- The search radius is 10 km, the §8.4 default (ADR 0006 said 8 km; corrected).

## Live results (2026-12-16, maps.mail.ru Overpass)

| Place | Expected | Result |
| --- | --- | --- |
| Varanasi (E16) | Map-only | Map-only: 194 attractions, 230 food places |
| Malari, Uttarakhand (E18-style village) | Insufficient | Insufficient: 1 attraction, 0 food places |
| Lisbon (E17) | Map-only | Not checked: the instance answered 504 (busy); covered by fixture tests |

overpass-api.de answered 502 "at capacity" throughout; the app showed "Not curated, map
coverage couldn't be checked yet" after 36 s, as designed.

## Consequences

- The coverage check can take 15–40 s on public Overpass. That is acceptable for a demo
  because the form stays usable meanwhile, but it is another reason to self-host
  Overpass before real use (ADR 0006).
- The 15/15 minimums are starting values (A-16), tuned with the T-116 audits.
