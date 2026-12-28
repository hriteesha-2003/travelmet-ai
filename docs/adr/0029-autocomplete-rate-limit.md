# ADR 0029: The autocomplete rate limit

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §16.3, §12.3, PLAT-06, DATA-01; task T-404; T-119 (the generation
  limit and the sliding-window limiter)

## Context

§16.3 lists two P0 limits:
- generation and regeneration: 5 per user per hour, and 1 active job per trip;
- autocomplete: 60 per user per minute, "debounced client-side".

T-119 built the generation limit: a sliding window in Redis that answers
`429 rate_limited` with `Retry-After`. Autocomplete (`GET /destinations/search`) had no
limit. T-404 asks for it, with the check "429 with `Retry-After` in tests". The web
app already waits 300 ms after typing stops and never searches for under 2 characters
(T-108).

## Decision

1. **The same limiter, a new key.** `autocomplete:{user_id}` uses the T-119 sliding
   window, so "60 per minute" means at most 60 in any 60 seconds. `Retry-After` is
   exact: the whole seconds until the oldest search leaves the window. The limit and
   window are settings, `AUTOCOMPLETE_LIMIT=60` and `AUTOCOMPLETE_WINDOW_S=60`.
2. **The check is in the service**, before Photon is asked. A refused search costs
   Photon nothing. Every request to the endpoint counts, cached answers included: the
   limit is on what one user may ask of the API.
3. **One 429 for every limit.** `app.core.rate_limit.rate_limited(retry_after_s, message)`
   builds the 429: code `rate_limited`, `Retry-After`, and `details.retry_after_s`.
   - Generation now uses it too. Its message is unchanged: "You can plan again in N
     minutes."
   - Search says "Too many searches. You can search again in N seconds."
4. **If Redis is down, search goes on unlimited** and logs `autocomplete_limit_unchecked`.
   Generation refuses with 503 instead, because it protects LLM cost (PLAT-06, K11).
   - Photon is still held to one request a second per process by the geocoder (T-108).
   - Search is how anyone starts a trip, and a store outage shouldn't stop that.
5. **The web app shows the API's message.** The destination box shows the API's own
   words for `rate_limited`, as it already did for `geocoding_unavailable`. It does not
   retry by itself; "Try again" stays.

## Consequences

- Tests:
  - The 61st search in a minute is 429 with `Retry-After: 40` when the first search
    was 20 s earlier, and it never reaches Photon.
  - A slot frees when the window passes.
  - Limits are per user.
  - The limit and window come from settings.
  - A down store lets searches through.
  - The defaults match §16.3.
  - Against real Redis (CI): the same 429 and `Retry-After`.
- While Redis is down, one user could search without limit. The per-process Photon
  throttle and the geocoder cache bound what that costs.
- The P1 limits are still to come: login and register (AUTH-08), assistant messages
  (PLAT-09, T-303) and the whole-API IP limit. Each would use the same limiter and
  `rate_limited`.
