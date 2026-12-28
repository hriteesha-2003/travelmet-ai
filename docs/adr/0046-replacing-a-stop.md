# ADR 0046: Replacing a stop with a nearby candidate

- Status: accepted
- Date: 2026-12-24
- Related: blueprint ITIN-05, §11.1, §10.6, §12.2 (`GET /trips/{id}/candidates`); task T-204; ADR 0044

## Context

T-204's check is "alternatives come from candidates only". The candidates live in the
planner's graph state, whose checkpoints expire after 30 days (§10.6). §11.1 names no
collection for them.

## Decision

- The save step also stores the trip's candidates in **`trip_candidates`**, one
  document per trip, replaced by each generation. Retention: until the trip or the
  account is deleted (it is in the account-deletion cascade).
  - Each entry is ready to become a stop, built by the planner from its own data: the
    place and its OSM source, visit length, entry fee, links, and §10.4's template
    reason.
  - The cost index's meal prices are kept with them, because a meal's price follows its
    slot.
- `GET /trips/{id}/candidates?near={aid}` reads the trip's current version and returns
  up to 3 places of the stop's kind (sight or food) that are not already in the plan,
  nearest first by straight-line distance. The distance is a derived `Fact`. An empty
  list gives a `reason`: `no_candidates_kept` (a plan made before T-204) or
  `none_left`.
- `replace {place_id}` is a fourth action on `PATCH …/activities/{aid}`. It accepts
  only one of the 3 places that would be offered now (422 `not_a_candidate`). The new
  stop keeps the old one's time and slot. It is not pinned, and the old note is
  dropped, since it was about the other place. Legs and the budget are worked out
  again as in ADR 0044.

## Consequences

- No search and no LLM when replacing. Every alternative is a place the planner found.
- Plans saved before this change have no pool. The screen says so and suggests
  planning again.
- The cross-user security test gains an `activity_id` and a `QUERIES` map. It ran
  without them since T-202, which would have failed in CI (`KeyError`). This fixes
  that.
