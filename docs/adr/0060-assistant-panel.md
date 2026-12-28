# ADR 0060: The assistant panel (S10)

- Status: accepted
- Date: 2026-12-25
- Related: blueprint S10, §14, ASST-01, ASST-02, ASST-04, ASST-05; task T-305;
  ADRs 0057, 0058, 0059

## Context

S10: a slide-over on desktop and a full sheet on mobile, with the trip context chip at
the top, suggested prompts, and DiffCards with Apply. T-305's check: it works as a
slide-over and as a mobile sheet.

## Decision

- **One drawer, two directions.** The trip page's header has "Ask the assistant". It
  opens the design system's drawer (vaul): from the right at 768 px and wider, 448 px
  wide, and from the bottom on a phone, 94% of the screen high. 768 px is where §14's
  layouts change from phone to tablet. A tablet gets the slide-over, because it has
  room to keep the plan in view beside the chat. The drawer is a labelled dialog
  ("Trip assistant"). Focus is trapped inside it and Escape closes it. The chat is
  loaded only when it is opened.
- **What it answers from.** The header names the trip, its dates and the plan the
  assistant reads: the trip's current version, as the worker does (`load_context`), and
  whether it is in review. The description says it answers from the trip, its plan and
  saved preferences, and says when something is unavailable.
- **The chat.** It is a list named "Conversation" (`aria-live="polite"`):
  - The traveller's questions.
  - Replies, each labelled "AI-written". Each of our notices goes under its reply with
    an "Unavailable" label, in our own words.
  - Failed replies, in muted text.
  - The answer being written, from the job's real events: the step it is on ("Looking
    at the weather…"), then the text as it arrives.

  The question box takes 1,000 characters, as the API does. Enter sends and Shift+Enter
  starts a new line. It shows the count near the limit. One question at a time: the
  box's Send is disabled while an answer is written. The API's own words are shown on a
  refusal (429 with the minutes to wait, 503 when the assistant is off).
- **Suggested prompts (ASST-05)** show while the chat is empty. They come from the trip:
  the weather on day 1, places to eat near the plan's first stop, and the budget if
  there is one. With no plan, a question about the destination. One tap asks.
- **DiffCard.** A reply with a proposal shows its code-written change summaries and the
  typical cost before and after, labelled Calculated. It says nothing changes until
  Apply, and that Apply makes a new version to review. Apply calls T-304's endpoint.
  Then the card shows the change as applied, with a link to the review, and the trip
  and the trips list are read again. A refusal (`proposal_stale`, `proposal_applied`,
  `job_running`) is shown in the API's words, and the button stays.
- **The demo** reads the chat, but has no question box and no Apply. It says why.

## Consequences

- The layout check measures the sheet at 360 and 320 px (two S10 screens) and the axe
  suite checks both states. A full-page screenshot of the slide-over shows it part-way
  in: the capture resizes the viewport, and the drawer reacts. At 1280 px, a
  viewport-only capture shows it in place.
- A tablet in portrait gets the 448 px slide-over over the plan, not a sheet.
