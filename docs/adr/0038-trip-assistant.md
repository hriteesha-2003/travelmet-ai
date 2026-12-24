# ADR 0038: The trip assistant: a separate graph that proposes, never writes

- Status: accepted, not built yet (P1, tasks T-301 to T-308)
- Date: 2026-12-24
- Related: blueprint §10.9, §16.5, D-27; ASST-01 to ASST-06; task T-410; ADRs 0014,
  0015, 0016, 0033

## Context

Users will want to ask about their trip and change it in conversation. A chat model
with write access could change a plan in ways no check has seen. And tool results
(place names, notes) can carry injected instructions.

## Decision

- The assistant is **its own small graph**, apart from planning: one LLM node, with
  read-only tools for the itinerary, nearby places, weather and the budget.
- Its one tool for changes, `propose_change`, returns a structured diff. The
  assistant never writes.
- **The user presses Apply.** That creates a new version through the same
  validation and budget functions as planning.
- Tool results are untrusted data, not instructions (§16.5). Conversations are
  scoped to a trip and its owner.

## Consequences

- Nothing of this is built yet. Versions already reserve `created_from: "assistant"`
  for applied changes.
- Applied changes can't bypass the critic, the budget or the source rules
  (ADRs 0015, 0016, 0033).
- It is a second model use beside the Planner, and it gets its own rate limit
  (PLAT-09).
