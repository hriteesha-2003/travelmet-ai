# ADR 0077: Seeding the places cache for the curated destinations

- Status: accepted
- Date: 2026-12-28
- Related: DATA-02, §11.1; ADR 0006, ADR 0076

## Context

With the Overpass mirror (ADR 0076) the deployed planner still failed with
`places_unavailable`: overpass-api.de and overpass.private.coffee both refuse Render's
shared address, and answer the build machine.

## Decision

`scripts/seed_places.py` asks Overpass, from a machine it answers, for each curated
destination's places (the dataset's centre and radius, exactly as the planner asks) and
stores the answers in the deployment's cache for `--days` (default 60). A curated plan
then reads its places from the cache and never calls Overpass.

## Consequences

- Plans for the curated destinations work on the free deployment. Other destinations
  still need Overpass to answer the host.
- The places are as of the seeding date; re-run the script before the entries expire.
- Stored on 2026-12-28: Jaipur 807 places, Kolkata 1,289, Singapore 3,582.
