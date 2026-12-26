# ADR 0065: Share links and exports

- Status: accepted
- Date: 2026-12-26
- Related: blueprint UC-10, ITIN-07, ITIN-08, S13, §12.2, §16.8, AC-25; task T-408;
  ADR 0003 (refresh tokens), ADR 0039 (security headers)

## Context

A traveller can share a read-only link to a trip and stop sharing it (ITIN-07), and
export the plan as a PDF and as an .ics calendar file (ITIN-08). §12.2 names
`POST /trips/{id}/share`, `GET /shared/{token}`, `GET /versions/{vid}/export.pdf` and
`GET /versions/{vid}/export.ics`. S13 is "read-only S8 without edit controls", with a
"Plan your own" call to action. T-408's check: the public link hides private data and
edit controls. No PDF library is a dependency, and adding one needs approval.

## Decision

- **One link per trip, made on the first ask.** `POST /trips/{id}/share` returns the
  trip's link, or makes it: 32 random bytes from `secrets`, 43 URL-safe characters.
  Asking again gives the same link. `GET` returns it, or nulls. `DELETE` removes it,
  and the link stops working at once. Sharing again makes a new token, so an old link
  never comes back. The demo can't share or stop sharing (`demo_read_only`).
- **A link always shows the plan approved now**, never a copy. A later approval shows
  up, and a trip without an approved plan can't be shared (409 `nothing_to_share`).
  Every link that leads nowhere (an unknown, malformed or stopped token, a deleted
  trip, a plan no longer approved) answers the same 404 `share_not_found`, so trying
  links teaches a stranger nothing.
- **The public answer is built field by field (`SharedPlan`), never by removing
  fields.** It holds the destination, dates, length, number of travellers, the
  exchange rate, the days and the cost. It leaves out:
  - the trip's and the version's IDs, the owner, and everything about the traveller:
    name, email address, origin, notes, interests, budget;
  - each stop's note (the traveller's own, ITIN-04), and its pin, which is how they
    plan, not part of the plan;
  - the budget's remaining amount and utilisation, which give the budget away;
  - what the checks found, because the budget check's message quotes the budget
    ("…over the budget of ₹50,000");
  - the review and generation records.

  A new field on a version therefore stays private until someone adds it here on
  purpose. `test_sharing.py` checks the answer's exact keys and that none of the
  private values appear in it anywhere.
- **Tokens are stored as issued, not hashed** (unlike refresh tokens, ADR 0003). The
  owner can copy their link again at any time, which needs the token. Someone who can
  read the `shares` collection can read the trips and versions it points to anyway, so
  a stored token gives them nothing more. A token gives read access to one approved
  plan, nothing else, and the owner can end it.
- **The shared page (S13)** reuses S8's day sections, with no editing or rating
  context, so they render no controls. The map is behind a button on phones and beside
  the days on desktop. The cost is S9 without the budget: no ring, nothing left or
  over. A value the traveller entered themselves is labelled "Traveller's estimate",
  not "Your estimate", through a small context the source badges read. The page asks
  search engines to leave it out, in a `<meta>` tag and, from nginx, an
  `X-Robots-Tag` header.
- **The PDF is a print page, `/trips/{id}/print`.** It shows the plan the trip page
  shows, with a "Save as PDF" button that opens the browser's print window. Every
  current browser can save from there, so no PDF library is needed, and the PDF looks
  like the app. The route replaces §12.2's `GET /versions/{vid}/export.pdf`. It is the
  traveller's own copy, so their notes and budget are in it. Print CSS keeps a stop's
  card or a budget line on one page.
- **The calendar file** has one event per stop: UTC start times from the day's date,
  the stop's local start and the destination's time zone. An end is given only when
  the visit's length is known, because an end time would otherwise be invented. The
  description has the "why" line, the day and slot, and the traveller's note. The text
  is escaped and folded at 75 octets without splitting a character (RFC 5545). The web
  app downloads it with the session's token and saves it under the API's file name.
- **Tokens stay out of the access log.** The API logs route templates
  (`/api/v1/shared/{token}`), not paths. nginx now logs through a format that writes
  `[token]` in place of a share token or a reset link's `?token=`, in the request line
  and in the Referer. A page opened from a share link sends its own address as the
  Referer on every request to the site. Other sites get only the origin
  (`strict-origin-when-cross-origin`, ADR 0039), and external links send nothing
  (`noreferrer`).

## Consequences

- Deleting a trip or an account deletes its share link (the deletion lists). The
  cross-user tests cover the three share routes and the .ics export.
- nginx's error log can't be reformatted. When the API can't be reached, it records
  the request line and Referer as sent, token included. A hosting platform's own
  request logs may too. Stopping and restarting sharing replaces a token that leaked.
- §16.3's whole-API limit (300 requests per IP per minute, P1) isn't built yet, so
  nothing limits requests to `GET /shared/{token}`. With 256-bit tokens, guessing one
  isn't possible, but the route can be called without limit.
- A shared page has no assistant, ratings, version history or issue list. A stranger
  sees the plan, not how it was made.
- Printing depends on the browser. Chrome, Edge, Firefox and Safari all offer "Save as
  PDF", but page breaks may differ a little between them.
