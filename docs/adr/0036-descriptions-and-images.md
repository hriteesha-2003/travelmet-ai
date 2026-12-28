# ADR 0036: Place descriptions and images from Wikidata, Wikipedia and Commons

- Status: accepted, not built yet (P1, task T-207)
- Date: 2026-12-24
- Related: blueprint §8.3, §8.9, D-10, D-22; DATA-03, DATA-11; tasks T-207, T-410;
  ADRs 0006 (places), 0033 (sources)

## Context

A place card is more useful with a line of description and a photo. A model would
happily write both, but its text would be unchecked and its "facts" unsourced. And a
photo found online is not ours to show.

## Decision

- Descriptions come from Wikidata's short description and Wikipedia's summary, with
  their licence and attribution. **The LLM never writes descriptions.**
- Images come from Wikimedia Commons, and only when the file's licence is on an
  allowlist. The credit is stored with the image and shown with it.
- Both are optional data. When either is missing, the place shows without it.

## Consequences

- Nothing of this is built in V1's P0 scope. Places already keep their OSM
  `wikidata` tag (ADR 0006), which T-207 needs to look them up.
- T-207's check: an image whose licence isn't on the allowlist is never shown.
- Each will be a new source type with its licence, under ADR 0033's rules.
