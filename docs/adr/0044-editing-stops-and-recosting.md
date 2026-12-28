# ADR 0044: Editing a stop, and working the budget out again in code

- Status: accepted
- Date: 2026-12-24
- Related: blueprint §8.5, §11.3, ITIN-04, BUD-04, MAP-06; task T-202; ADR 0007, ADR 0043

## Context

T-202 lets the user remove a stop, change its start time or note, and pin it. The
budget must follow, "with no LLM call" (BUD-04). A version keeps its days, budget and
issues, but not the research the planner had: the candidates, opening hours and the
road distance matrix.

## Decision

- `PATCH /versions/{vid}/activities/{aid}` takes `update` (`start`, `note`, `pinned`)
  or `remove`, plus the version's `revision`. It goes through `apply_change("edit")`
  (ADR 0043): in place under review, and a new version for an approved or rejected one.
- A new `start` puts the stop in the slot that time falls in (the critic's `slot_of`),
  and the day is sorted by time.
- **Legs.** A stop whose previous stop changed gets a new leg: a straight-line
  estimate (ADR 0007's fallback, reason `edited_stop_order`), the mode chosen by the
  trip's transport rule, and minutes rounded up as the planner stores them. A day whose
  stops changed is drawn straight between them, marked approximate (dashed, MAP-06).
  Unchanged legs keep their road values.
- **Budget** (`app/planning/recost.py`): the §8.5 lines from the curated dataset, the
  same as `budget.estimate`.
  - Stay and food come from the cost index.
  - Transport comes from the stored legs and the dataset's fares.
  - Activities come from each stop's stored entry fee. A stop priced at one of the
    cost index's meals (value and source) is a meal, counted in food.
  - Then the 10% buffer. The total is converted with the rate the version was made
    with (`version.fx`), so the trip currency doesn't change between edits.
- **Issues.** The budget check is redone (`critical` when the typical cost is over
  budget). Opening hours, travel time and meal checks need the research, so they are
  not run again. An `info` issue says so, once.
- A `note` (up to 300 characters) is the user's own text. It is shown as "Your note",
  has no source badge, and is never sent to the LLM.
- Web: an "Edit stop" button on each card opens an inline form, with Remove behind a
  confirmation. It is offered only where the API would accept the edit: not the demo,
  only the trip's current version, and not while a plan is being made. An edit of an
  approved plan leads to the review page for the new version.

## Consequences

- No LLM and no network: the tests stub the LLM client and `httpx` and fail if
  either is called.
- An edited leg is an estimate. Re-planning (T-207) gets road values back.
- The meal rule depends on the planner pricing meals from the cost index. Fees and
  meals share the cost index's source, so they are told apart by value. A fee is one
  amount (low = typical = high), and the curated meals are ranges. A sight would count
  as food only if a meal were entered as a single amount equal to its fee. A stored
  `kind` on each stop would remove this rule; it is left for when the planner's output
  changes anyway.
