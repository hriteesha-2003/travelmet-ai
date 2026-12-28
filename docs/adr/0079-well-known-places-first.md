# ADR 0079: Well-known places first, doubtful ones last

- Status: accepted
- Date: 2026-12-28
- Changes: the candidate score of ADR 0072; the Planner's request (§10.3)
- Related: DATA-02, PLAN-03, PLAN-16; ADR 0006, 0069, 0072

## Context

A live Darjeeling plan opened with a bird sanctuary in another state, skipped the zoo and
sent the traveller to "Local Tibetan BLIND DATE top fancy market". The map is searched as a
square, whose corners reach past the radius; any Wikidata item counted as equally notable;
and the names mappers write were taken as they are.

## Decision

- **Radius**: places past the search radius are left out (unless too few sights remain).
- **Fame**: a sight's notability grows with the number of languages that have a page on
  its Wikidata item, up to 25. One request per 50 items, cached 30 days. When Wikidata
  doesn't answer, any item counts fully, as before.
- **Weights**: 0.3 interest, 0.2 meaning, 0.4 notability, 0.1 closeness.
- **Interests**: a museum with no stated subject, and any place in a historic building,
  also serve "history".
- **Doubtful**: names that are adverts, notes or only a kind of place ("Food Stalls"),
  offices, military land and private places lose 0.4. They stay as a last resort.
- **Places to eat**: how well one is described stands in for fame; chains get none of it.
- **Suggested**: each day's request names the sights the clustering step found to fit
  that day, and the Planner is asked to use them unless it has a reason not to. The
  critic still checks the plan.

## Consequences

- With the same data, Darjeeling's days now suggest Batasia Loop, Tiger Hill, the zoo and
  the Peace Pagoda; Kolkata's start with the Indian Museum and the Victoria Memorial.
- A name can lower a place's score, never raise it, so editing one gains nothing (§16.5).
- The name rules read English. A wrong Wikidata link in OpenStreetMap still misleads.
- The evaluation report was made with the earlier ranking.
