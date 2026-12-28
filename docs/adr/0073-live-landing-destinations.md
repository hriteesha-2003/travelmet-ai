# ADR 0073: The landing page's cities, live from the API

- Status: accepted
- Date: 2026-12-27
- Changes: S1's destination cards (T-411), which were bundled with the web app
- Related: DISC-02, DATA-03, DATA-11, §8.9, §16.2; ADR 0049, ADR 0069

## Context

The owner asked for the public pages to be "dynamic like a real website". The cards
listed three cities hard-coded in the web app, with bundled photos and no current data.

## Decision

- `GET /api/v1/destinations/featured`, public (no user data): every curated destination,
  by name, with:
  - its Wikipedia summary and Commons photo, through the Wikimedia adapter by the
    dataset's new `wikidata` field (checked on Wikidata on 2026-12-27: Jaipur Q66485,
    Kolkata Q1348, Singapore Q334), converted to the itinerary's public models, which
    check the licence and host again;
  - today's Open-Meteo forecast, for the date in the city's own time zone.
- Every part is cached by its adapter, and the answer carries
  `Cache-Control: public, max-age=600`. A part that can't be fetched is null.
- A Commons photo whose credit points elsewhere ("see above", a montage's) is not kept:
  beside the photo it credits no one. Jaipur's lead image is one.
- The web app shows the live list; until it answers, or if it fails, the bundled cards
  stand in, with no weather.

## Consequences

- A city added through the coverage audit appears on the landing page without a web
  release.
- Each Wikipedia summary links to its article (CC BY-SA); each photo names its author and
  licence (DATA-11).
- One more public route, listed in `tests/security/inventory.py`.
