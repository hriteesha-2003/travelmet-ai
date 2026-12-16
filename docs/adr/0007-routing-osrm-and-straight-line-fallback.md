# ADR 0007: Routes from OSRM, with a labelled straight-line fallback

- Status: accepted (2026-12-16), T-114
- Relates to: DATA-04, MAP-02, MAP-06, D-11, D-23, §8.3, §9.2, §13.3, assumptions A-03, A-16

## Context

DATA-04 needs a route matrix (to cluster stops into days and order them) and route
geometry (for the map), with a clearly labelled straight-line fallback. §8.3 gives the
rules for modes OSRM cannot route: walking = distance ÷ 4.5 km/h, transit = driving time
× 1.5, and straight line × 1.3 when OSRM fails, all `derived` with low confidence.

## What we found (A-03, checked 2026-12-16)

- The demo server (router.project-osrm.org) answers `driving`, `foot`, `walking` and
  `bike` with the same car route (Hawa Mahal → Albert Hall: 2,474 m, 194 s for every
  profile). It serves car routing only, whatever the URL says.
- The table and route services answered in about 0.6 s each for three Jaipur stops.

## Decision

- `app/integrations/routing.py`: `OsrmRouting.matrix(points)` (table service) and
  `.route(points)` (route service, GeoJSON geometry, one leg per hop). Both ask for the
  driving profile only, and **always** return a result; they never return `Unavailable`,
  because §9.2 continues with straight lines.
- **OSRM answers**: `api_live`, name "OSRM", status verified, confidence high, ODbL with
  OpenStreetMap attribution, `approximate=False`. Cached 7 days (§11.1), keyed by the points
  rounded to 5 decimals (about 1 m).
- **Fallback** on timeout, connection error, any non-200 after the retries, a non-JSON
  answer, a code other than `Ok`, or a wrong-sized answer: distance = straight line × 1.3;
  `derived`, name "Straight-line estimate", status estimated, confidence low, reason
  `routing_unavailable`, `approximate=True`. A route's geometry is then the straight
  segments between stops, which the map draws dashed and labels "approximate" (MAP-06).
  Fallbacks are never cached, so the next request tries OSRM again.
- **Unroutable pairs** inside a good answer (OSRM's `null`, e.g. no road) get the same
  estimate and are listed in `approximate_pairs`, so `leg()` labels just those cells low.
- **Fallback driving time** needs a speed that the blueprint does not give. It uses
  **20 km/h** (a typical city average), only when OSRM failed, labelled like the
  distance. It belongs with the A-16 starting values to be tuned in M2.
- **Legs by mode** (`leg(matrix, i, j, mode)`): taxi uses OSRM's time as measured;
  walk and transit apply the §8.3 rules and are `derived`, confidence low, naming the
  rule ("Calculated: distance ÷ 4.5 km/h") and keeping the matrix value as `inputs`.
  No public-transit routing is claimed (D-11).
- Requests are limited to 100 points (the demo server's table limit); candidate lists
  are capped well below that (§9.4).

## Consequences

- Transit times come out short for short hops (2.5 km: 4.9 min by transit vs 3.2 min by
  taxi), because the rule has no waiting time. That is the blueprint's rule, labelled
  low confidence; revisit it with the A-16 tuning.
- The demo server has no SLA. Before any real use, point `OSRM_BASE_URL` at a
  self-hosted OSRM, which would also allow real foot profiles (§21).
