# ADR 0006: Places from Overpass, one batched query per destination

- Status: accepted (2026-12-16), T-113
- Relates to: DATA-02, DATA-08, DATA-12, §8.3, §9.2 (`places_unavailable`), §13.3, §21, assumption A-02

## Context

DATA-02 needs attractions, restaurants and accommodation around a destination, normalised
to one `Place` model with OSM tags kept. T-113 asks for one batched query per destination,
a cache, and duplicates merged. A-02 assumed public Overpass tolerates this.

## What we found (A-02, checked 2026-12-16)

- The main public instance (overpass-api.de) states about 10,000 requests and 1 GB a day
  per user, answers 429 when a user's slots are taken and 504 when it is short of
  resources. Its listing on the OSM wiki says it is for the OSM community, that use by
  apps that only read OSM data is "strongly discouraged", and that commercial use is
  against its policy in almost all cases.
- During development it was at capacity for several minutes ("All query workers are busy
  and the request queue is full", HTTP 502), so it is not reliable either.
- Another public instance (overpass.private.coffee) was broken and answered HTTP 200 with
  an HTML error page.
- The same query on maps.mail.ru's public instance took 13.8 s for central Jaipur
  (8 km): 280 attractions, 234 food places, 204 stays after merging.
- The first form of the query, `around:` with these tag filters, timed out; a global
  `[bbox:…]` is much cheaper for the server.

## Decision

- `app/integrations/places.py`: `OverpassPlaces.around(lat, lon, radius_m)` sends one
  POST with three output sets (`.attraction`, `.food`, `.stay`), `[timeout:25]`, a square
  bounding box reaching `radius_m` (default 10 km per §8.4, clamped to 0.5–25 km) from the centre,
  and a safety cap per set (2000 / 2000 / 1000).
- **What counts as what.** Stays: tourism=hotel, guest_house, hostel, motel, apartment.
  Food: amenity=restaurant, cafe, fast_food, food_court. Attractions: tourism sights
  (museum, gallery, viewpoint, zoo, aquarium, theme_park, attraction), historic
  (monument, castle, fort, palace, ruins, archaeological_site, city_gate, tomb), leisure
  (park, garden, nature_reserve), marketplaces and malls (shopping interest), and only
  notable memorials and places of worship (with a `wikidata` tag), which are otherwise
  very numerous. Everything needs a name. Nightlife venues are not fetched yet.
- **`Place`**: `id` ("osm:way/123", the itinerary's `place_id`), English name when OSM has
  `name:en`, category, kind (the most specific tag: tourism=attraction + historic=fort is
  a fort), coordinates (a way's centre), every OSM tag, `also_ids`, and an `osm` SourceRef
  with the element URL, retrieval time, ODbL licence and attribution.
- **Duplicates**: the same Wikidata item, or the same category and name (ignoring case,
  accents and punctuation) within 150 m, are one place. The entry with the most tags is
  kept (ways and relations win ties), gains the others' missing tags, and lists their ids.
- **Failures**: timeouts, 429 and 5xx are retried twice with backoff (shared plumbing,
  ADR 0004); anything else, a non-JSON answer, an unexpected shape, or a 200 whose
  `remark` reports an error (Overpass's way of saying the query timed out) becomes
  `Unavailable(reason="places_unavailable")`. Failures are never cached.
- **Cache**: 7 days (§11.1) per (centre rounded to 4 decimals, radius, query version), so a
  destination is queried at most about once a week and E19 (Overpass down, cache
  present) plans from the cache. `QUERY_VERSION` is bumped whenever the query or the
  normalisation changes.
- **Server**: `OVERPASS_URL` stays at overpass-api.de as §8.3 says, for a low-traffic demo
  only (§21). Switch it with one setting to another public instance when that one is
  busy, and to a self-hosted or commercial Overpass before any real use.

## Consequences

- T-116's coverage audit and the planner's research step call this adapter; the audit
  reads `counts` for the Map-only minimums (15 attractions, 15 food places).
- In the Jaipur sample, generic parks ("Park", "Public Park") are most of the attractions
  and only 4% of attractions have a Wikidata tag. Ranking and filtering belong to the
  planner's candidate step (T-118 onwards) and the coverage audit, not to this adapter.
