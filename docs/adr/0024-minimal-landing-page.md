# ADR 0024: The minimal landing page and its hand-off to Create Trip

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §15 S1 and S5, §8.9 (attribution), §16.6 (LLM privacy), §16.9
  (retention), DISC-01; task T-132; ADRs 0022 (honest-data), 0023 (demo)

## Context

S1 in P0 is minimal: the headline "Your next journey, intelligently planned.", a
supporting line, a compact search handing off to S5, three-step how-it-works, "Try
the demo", and a footer with About, Privacy and Terms. The T-132 check: "Search hands
off to S5". The full editorial landing, its photo and the destination grid are P1
(T-411).

Three facts shape the search. Destination search needs a signed-in user
(`/destinations/search` takes the current user, and calls a rate-limited public
service). Create Trip is behind sign-in. A visitor who searches is usually not
signed in yet.

## Decision

- **The hand-off is the URL.** The search navigates to `/trips/new?destination=…&
  start=…&days=…&travellers=…&budget=…&currency=…`, with only the values entered.
  Sign-in keeps the whole path in `?next=`, and so does the link to sign-up, so the
  search arrives in S5 after either. `features/trips/handoff.ts` writes and reads it.
- **S5 decides.** "Where to?" is free text, which S5's own destination search looks
  up. S5 isn't sent a guessed place. The dates are checked against the browser's
  calendar only; S5 checks them against the destination's. A URL value S5 couldn't
  use is dropped, not corrected: an impossible day, a start without a length, more
  than 7 days, a traveller count out of range, an unknown currency or an unreadable
  budget. A hand-edited URL can't put anything into the form that the form wouldn't
  accept.
- **No photo yet.** The hero uses the design tokens, like the sign-in panel: photos
  need licensed images with credits (DATA-11, P1).
- **The footer pages say only what the code does.** Privacy lists:
  - what is kept and for how long, from the TTLs in code (jobs, events and
    checkpoints 30 days; AI request records 90 days; sessions 7 days);
  - what the Planner receives, from its payload (`app/planning/prompt.py`);
  - that account deletion (AUTH-07, P1) isn't available yet.

  The Planner payload includes the dates and a weather note, and not the budget. That
  differs from §16.6's list, so the page follows the code. About credits each data
  source with the attribution its adapter stores, and holds the system status card
  that the old home page showed. Terms says plans are suggestions, and that nothing
  is booked. Both pages say they will be reviewed before a public launch.
- "Try the demo" shows for visitors only: for someone signed in, it would replace
  their session with the demo's.

## Consequences

- Privacy and Terms are a development build's notes, not reviewed legal text. They
  must be reviewed before any public deployment (§28), and updated when account
  deletion lands.
- §16.6 should be updated to match the payload: dates and weather notes are sent,
  the budget isn't.
- The search can't suggest places as you type until the visitor is signed in. T-411
  can add the curated destinations as choices, as they need no lookup.
