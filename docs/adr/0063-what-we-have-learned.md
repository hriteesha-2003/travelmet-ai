# ADR 0063: "What we've learned" and clearing it

- Status: accepted
- Date: 2026-12-25
- Related: blueprint PERS-03, D-16, §12.2 (`GET`/`DELETE /users/me/signals`), §16.9;
  task T-308; ADRs 0061, 0062

## Context

PERS-03: a "What we've learned" page to view and clear signals. D-16: personalisation
the user can see and reset. T-308's check: clearing removes the effect.

## Decision

- **`GET /users/me/signals`** returns what new plans use: each kind learned, its
  direction and the places behind it. It also returns what isn't learned yet: one
  place so far, or ratings that disagree. Both come from the same function and the same
  ratings (the newest 500 of stops) that planning reads, so the page shows exactly what
  a plan would use.
- **`DELETE /users/me/signals`** deletes what the signals are made from: the user's
  ratings of stops. Ratings of whole plans and of assistant replies stay, because they
  teach nothing. Nothing else holds a signal, so the next plan is exactly as if the
  stops had never been rated. The test of the check plans before and after, through the
  same nodes. The demo account can't clear (403 `demo_read_only`), and has no ratings to
  clear.
- **The page** (`/learned`):
  - "Used in new plans": "Fewer palaces: you didn't like Hawa Mahal and City Palace";
  - "Not learned yet", with what would teach it: "Rate 1 more fort the same way…";
  - "Clear what we've learned", behind a dialog that says what is deleted and what
    isn't. Plans already made don't change.

  It is linked from the profile page (S11) and from "How is this plan?" on the trip
  page.

## Consequences

- Clearing is all or nothing. Forgetting one kind means rating its places again the
  other way, or clearing everything. A per-kind clear can come later.
- After a clear, the thumbs on stops show unrated, because the ratings are gone.
