# ADR 0005: Trip model, form choices and date rules

- Status: accepted (2026-12-16), T-109
- Relates to: TRIP-01, TRIP-02, TRIP-03, TRIP-04, §8.4, §11.1, §11.2, §12.1, D-24

## Context

TRIP-01 lists the trip fields. The blueprint fixes some of their allowed values: pace
(relaxed, balanced, packed), the stay tiers (budget, mid-range, premium, §8.4), 1–7 days
(D-24), 1–10 travellers and notes of at most 500 characters. It leaves the travel
styles, interests, transport modes and currencies open. TRIP-02 says the start date
runs "from today to +18 months", which depends on whose "today" is meant.

## Decision

**Choices** (in `app/modules/trips/options.py`, shared with the web app through OpenAPI).
Each list is drawn from the blueprint's examples and its evaluation set (§19):

| Field | Values | Notes |
| --- | --- | --- |
| style | cultural, foodie, outdoors, budget, family | The styleguide's three, plus "budget" (E11) and "family" (E03, E10) |
| interests | history, culture, art, food, nature, shopping, photography, nightlife | 1–5 per trip, no repeats; they become the Planner's "why" tags (PLAN-11) |
| pace | relaxed, balanced, packed | Blueprint |
| stay_tier | budget, mid_range, premium | Blueprint §8.4 |
| transport | walking, public_transit, taxi, mixed | Taxi covers ride-hail and auto-rickshaw fares in the cost index (§8.4) |
| currency | 31 ISO 4217 codes with ECB reference rates | Frankfurter's set (DATA-06); the FX adapter task re-checks it |

Changing a list is a one-line change plus regenerated types. Adding a value is safe.
Removing one needs care, because stored trips keep their values.

**Budget** is `{amount_minor, currency}` as in §11.1: a whole number of minor units
(paise, cents), greater than 0 and at most 10¹². No floating-point money.

**The server decides the destination's time zone and tier.** The client sends the
search result it picked: name, region, country, country code, coordinates and OSM id.
The server looks up the IANA zone offline (as in T-107) and the coverage tier (as in
T-108). It ignores any zone or tier the client sends, so a tampered request can't claim
"curated". If no zone can be found, the API returns a field error on `destination`
(TRIP-03).

**"Today" is today at the destination.** A trip's days are the destination's days.
At 20:00 UTC on 16 December it is already the 17th in Kolkata, so a Kolkata trip can't
start on the 16th, while a New York trip still can. The window ends on the same day of
the month 18 months later, moved back to the month's last day when needed (31 Aug →
29 Feb). This needs the IANA database through `zoneinfo`. Windows Python ships without
it, so `tzdata` was added as a dependency (approved by the user). The Docker image
already had the data.

**Errors.** Rules the server checks itself (date window, unresolved destination, bad
cursor) return the same 422 `validation_error` shape as schema errors, with one
`{loc, msg, type}` entry per field. The UI therefore treats both kinds alike, and no
user input is echoed back.

**Storage.** Dates are stored as `YYYY-MM-DD` strings, which sort correctly and carry
no false time or zone. `end_date` (start + days − 1) is stored for grouping. The indexes
are `user_id + start_date` and `user_id + status` (§11.1). New trips start as `draft`
(§11.2).

**Listing (TRIP-04).** `GET /trips?group=upcoming|in_review|past&cursor=&limit=`:
- **Past:** the trip's last day is before today (UTC date, for display only), whatever
  its status.
- **In review:** status `in_review` and not past.
- **Upcoming:** everything else, including drafts.

Upcoming and in-review lists show the soonest trip first; past lists show the latest
first. Cursors are opaque base64url text holding (start date, id), so paging stays
stable when trips share a start date.

## Consequences

- The S4 screen description says "Upcoming / Drafts / Past" while TRIP-04 says
  "Upcoming, In review, Past". The API follows TRIP-04; drafts appear in Upcoming.
  T-111 can revisit the tabs.
- Schema errors use Pydantic's default wording (for example, "Input should be less than
  or equal to 7"). T-110 shows its own messages from the same rules (TRIP-02); the
  server's `type` codes are stable enough to map.
