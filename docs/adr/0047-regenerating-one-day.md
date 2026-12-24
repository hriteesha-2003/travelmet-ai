# ADR 0047: Regenerating one day, keeping pins

- Status: accepted
- Date: 2026-12-24
- Related: blueprint PLAN-09, §10.5, §11.3, §12.2 (`POST /trips/{id}/regenerate`); task T-205; ADR 0043, ADR 0044

## Context

T-205's check is "other days unchanged". The planner can already re-plan only some
days: a revision (§10.5) sends the model the days the critic sent back and keeps the
rest. Pinned stops must stay, but the critic's auto-fixes move and swap stops without
knowing about pins.

## Decision

- **API.** `POST /trips/{id}/regenerate {scope: "day", target}` queues a generation job
  of type `regenerate`, carrying `{version_id: the trip's current version, day}`.
  - It has the same limits and errors as `/generate`, plus 409 `no_plan_yet` and
    422 `invalid_day`.
  - The demo can't regenerate, even with live demo generation on: it writes a version.
- **Graph.** The same graph runs, on a new thread.
  - `load_context` reads the version into `regeneration`: its days as a draft, its
    own days and issues, and the day's pinned stops.
  - The first Planner call is a revision of that one day. Places from other days and
    the pins are not offered. The pins are sent as `fixed` stops (name, slot, start,
    visit length) for the model to plan around.
  - `fixed` and `issues` are left out when empty, so a first request reads exactly as
    before (`exclude_defaults`).
  - After the model answers, the pins are put back in code.
  - After the critic, `review_with_pins` puts each pin back at its own time and moves
    the day's other stops around it. The checks then run again on the result. Only
    the regenerated day can go back to the Planner.
  - A pin that is no longer among the candidates fails the job
    (`pinned_place_unavailable`) before any LLM call.
- **Save.** The regenerated day is built like any generated day. Every other day is
  copied from the source version unchanged. The budget is worked out again over all
  the days, from this run's cost estimates (`recost_with`).
  - Issues: the source's for the kept days, this run's for the day and the trip, and
    the budget check redone.
  - The result is a new version (§11.3), with `derived_from` set and status from its
    issues, and it then waits for review as any generation does.
- **Web.** Each day has "Plan day N again" (when the plan can be changed). It asks
  first, then opens the planning screen.

## Consequences

- Kept days are exact copies, weather and legs included. They are not checked again;
  their earlier issues stay with them.
- Regenerating costs one generation against the user's limit and the daily cap.
