# ADR 0069: Staying within Wikimedia's rate limits

- Status: accepted
- Date: 2026-12-26
- Related: blueprint DATA-03, DATA-11, DATA-12, §8.3, §13.3, assumption A-06; task T-207;
  changes ADR 0049

## Context

ADR 0049 shipped the description and photo adapter tested against mocks only: "Not yet
run against the live Wikimedia APIs." A-06 asks for a test on launch-city places. On
2026-12-26 the adapter ran against the live APIs with the app's own User-Agent, with no
`CONTACT_EMAIL` set:

- Indian Museum (Kolkata) and Hawa Mahal (Jaipur) each got a Wikipedia excerpt and a
  Commons photo under an allowed licence (CC BY 3.0, CC BY-SA 4.0). The photo was served
  from upload.wikimedia.org (HTTP 200). Every field the adapter reads was there.
- From the twelfth request in a few seconds, nothing succeeded. Gardens by the Bay got
  only Wikidata's 23-character line and no photo, and the next two searches were answered
  429. Asked again a minute later, one request every 2 s, Gardens by the Bay has a
  495-character summary and a P18 image.

What Wikimedia publishes (read on 2026-12-26):

- [Wikimedia APIs/Rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits),
  new in 2026 and "subject to experimentation and change": 10 requests a minute for an
  unidentified client, 200 for a client with a compliant User-Agent, and more for
  authenticated and bot accounts. After a 429 with no Retry-After, wait at least five
  seconds or back off exponentially.
- [Robot policy](https://wikitech.wikimedia.org/wiki/Robot_policy): unauthenticated
  clients stay below 5 requests a second overall, and respect Retry-After.
- [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy):
  an informative User-Agent with contact information, "or they may be blocked without
  notice".

Under those limits the adapter did three things wrong:

1. It allowed 5 requests a second (a 0.2 s throttle). That is the edge of "below 5 a
   second", and over 200 a minute.
2. It retried a 429 after 0.5 s. That retry can't succeed, and it spends the next
   minute's allowance.
3. When one part failed (the summary or the photo), it cached the rest for 30 days. The
   stop kept the poorer answer for a month.

## Decision

- At most one request every 0.3 s: 200 a minute, 3.3 a second.
- A 429 from Wikimedia is final. `request_json` takes `retry_rate_limited=False`; other
  providers keep their retry. After a 429 the adapter sends nothing to Wikimedia for
  60 s. Stops planned in that minute go without a description or photo (the §8.3
  fallback: their OSM facts), and are asked about again next time.
- An answer is cached only if every request for it succeeded. One that lost a part is
  used for this plan and not kept.
- `CONTACT_EMAIL` matters most here. Without it the User-Agent carries no contact, and
  the 429s above came at the unidentified rate. [docs/deploy.md](../deploy.md) says so.

## Consequences

- Descriptions take longer the first time. Each stop with a Wikidata tag needs up to
  three requests, so 20 stops need up to 60 requests, about 18 s. The 30-day cache
  serves them after that.
- With planning on and no `CONTACT_EMAIL`, most stops in a long plan will have no
  description or photo. That is honest, but poorer.
- The pause belongs to one worker process. Two workers each keep their own.
- Not checked: the rate with a contact address in the User-Agent. We don't send an
  invented one. Wikimedia says the 2026 limits may change.
- ADR 0049's last consequence no longer holds: the adapter has now run against the live
  APIs, as above. Its thumbnail rewrite (thumb.wikimedia.org to upload.wikimedia.org)
  worked on both photos.
