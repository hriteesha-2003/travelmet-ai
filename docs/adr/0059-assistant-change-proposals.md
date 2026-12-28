# ADR 0059: Change proposals and Apply

- Status: accepted
- Date: 2026-12-25
- Related: blueprint ASST-04, §10.9, §11.3, §16.5, BUD-04, ITIN-04; task T-304;
  ADRs 0043, 0044, 0057, 0058

## Context

§10.9: the assistant has one `propose_change` tool that returns a structured diff; it
never writes, and Apply creates a new version through the same validation and budget
functions. T-304's check: Apply creates a version through the same validation.

## Decision

- **A proposal is the traveller's own edits.** The model may ask for five actions:
  remove a stop, move it (to a day, at a position), retime it, pin it, unpin it. These
  are exactly the plan's hand edits (T-202, T-203). There's no field for text: a
  note in the plan stays the traveller's words, so injected text can't reach the plan
  through a proposal (§16.5). It can't add a place either: Replace (T-204) offers
  the stop's own candidates.
- **Drafting.** When the choice includes `propose_change`, the tools node also looks up
  the whole itinerary, and the assistant node asks for the changes (JSON,
  `ChangeList`). The schema is narrowed to this plan's stop ids and days, with the
  usual one repair. The changes are then run on a copy of the version by the plan's
  edit functions (`edit_content`, chained); a change they refuse isn't proposed. The
  summary of each change ("Remove Hawa Mahal from day 2") and the budget's typical
  total before and after are written in code from the plan, not by the model. The
  answer is told about the proposal as a lookup and says nothing changes until Apply.
  A proposal that can't be made adds our own notice.
- **Stored on the reply.** The proposal (id, version id, revision, changes, totals,
  status) is part of the assistant's message in the chat, so it is the owner's and
  goes with the trip.
- **Apply**: `POST /trips/{id}/assistant/proposals/{pid}/apply` runs the same chained
  edit functions on the version as stored, through `apply_change("assistant")`: a new
  version every time, `created_from: assistant`, `derived_from` the proposed-on
  version, back to review (§11.3). It is refused (409 `proposal_stale`) if the trip's
  current version or its revision has changed since, so a proposal is never applied
  to a plan it wasn't made for. A proposal is applied once (409 `proposal_applied`).
  The demo account can't apply. Planning in progress answers 409 `job_running`.

## Consequences

- A change request costs one more model call (two with a repair).
- The test of the check compares an applied proposal with the same edits made through
  the edit endpoint's service: the same days, budget, issues and status.
- "Replace this with something quieter" gets an answer, not a proposal; the traveller
  uses Replace.
