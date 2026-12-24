# ADR 0045: Reordering stops within and across days

- Status: accepted
- Date: 2026-12-24
- Related: blueprint ITIN-04, WCAG 2.2 SC 2.1.1 and 2.5.7; task T-203; ADR 0043, ADR 0044

## Context

T-203 asks for reordering, within a day and across days, by accessible drag and drop.
Its check is "keyboard reordering works". Reordering changes times as well as order.

## Decision

- **API.** `move {day, index}` is a third action on `PATCH /versions/{vid}/activities/{aid}`.
  - The stop goes to `index` in that day, counted without the stop itself.
  - The user's order is kept. The moved stop starts when the stop before it ends,
    plus the travel between them, rounded up to 5 minutes. If it is first, it keeps
    its own start.
  - Later stops move back only as far as they must. A stop with no known visit
    length counts as an hour for this. That figure is a scheduling rule and is never
    shown.
  - Slots follow from the new times. 409 `day_too_full` if a stop would start after
    midnight. 422 `invalid_day` for a day the plan doesn't have.
  - Legs, the day's line and the budget are worked out again as in ADR 0044.
- **Pointer.** @dnd-kit (approved dependency) drags a card by its handle. Each day is a
  sortable list, and a drop target for its end.
- **Keyboard.** Our own handling on the same handle, not dnd-kit's keyboard sensor,
  which moves by measured coordinates. The steps:
  - Space or Enter picks the stop up.
  - Up and Down step through every place it could go, in reading order, across days.
  - Space or Enter drops it, and Escape (or leaving the handle) cancels.
  - A polite live region announces each step ("Day 2, position 1 of 3"), and the card
    shows the same text.
- **One pointer** (2.5.7). The stop's editor has "Move to": a day, a position, and a
  Move button.

## Consequences

- The keyboard path doesn't depend on layout, so jsdom tests it fully. Pointer
  dragging is not covered by automated tests. It needs a real browser, and it is on the
  T-406 manual checklist.
- Moving a stop never reorders it again by time. Opening hours are not checked again
  (ADR 0044's info issue says so).
