# ADR 0074: Open-Meteo's geocoding when Photon fails

- Status: accepted
- Date: 2026-12-28
- Related: DATA-01, TRIP-03, A-01; ADR 0002 (Photon for autocomplete), ADR 0073

## Context

On the deployed demo (Render's free plan) Photon's public instance refused every search,
while it answered the build machine: shared hosting addresses are often blocked. Each
search also waited out Photon's 8 s timeout and two retries, about 25 s, before the
search box said "temporarily unavailable". Open-Meteo answered from the same host (the
landing page's weather).

## Decision

- When Photon fails, `PhotonGeocoder.search` asks Open-Meteo's geocoding API
  (`geocoding-api.open-meteo.com/v1/search`): cities and towns from GeoNames, with
  their time zone. Each result's source names it, under CC BY 4.0 with GeoNames'
  attribution. Answers are cached like Photon's.
- After a Photon failure, Photon is skipped for 10 minutes in that process, so a search
  goes straight to the fallback and answers in about a second.
- If both fail, the curated destinations are still found by name (as before), and
  otherwise the search is honestly unavailable.
- `GEOCODING_FALLBACK=false` turns it off.

## Consequences

- Any city can be searched on the free deployment.
- GeoNames lists populated places, not regions: "Kashmir" finds villages of that name,
  "Srinagar" finds the city. Photon, when it answers, still finds regions.
