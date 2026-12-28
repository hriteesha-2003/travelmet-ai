# ADR 0076: An Overpass mirror when the first server fails

- Status: accepted
- Date: 2026-12-28
- Related: DATA-02, §21; ADR 0006 (one batched Overpass query), ADR 0074, ADR 0075

## Context

The first plan on the deployed site failed in 21 s with `places_unavailable`: like
Photon (ADR 0074), overpass-api.de answered the build machine but not Render's shared
address. The public mirror overpass.private.coffee answers with the same API.

## Decision

`OverpassPlaces` asks `OVERPASS_URL`, then each of `OVERPASS_FALLBACK_URLS` in turn
(default: overpass.private.coffee), and keeps the first complete answer. A refusal, an
unreadable answer and a "runtime error" remark (incomplete elements) all move on to the
next server. Every server gets the same query, throttle, timeout and retries.

## Consequences

- A plan's places come from whichever server answered; the source still names
  OpenStreetMap, with its licence and the element links, as before.
- Each extra server is another community service with its own fair-use terms.
