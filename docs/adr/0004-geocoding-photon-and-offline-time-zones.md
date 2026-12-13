# ADR 0004: Geocoding with Photon, offline time zones, shared adapter plumbing

- Status: accepted (2026-12-13), T-107
- Relates to: DATA-01, DATA-08, DATA-09, DATA-12, §8.3, §11.1 (`cache`), §13.3, assumption A-01

## Context

DATA-01 needs place search returning name, coordinates, country and time zone. §8.3 names
Photon (komoot's public instance) for search and `timezonefinder` for time zones, computed
offline. DATA-08 requires a timeout, at most 2 retries with backoff, response validation,
a TTL cache and a typed `Unavailable` for every adapter. DATA-12 requires polite use:
an identifying User-Agent with a contact address, throttling, and caching.

## Decision

- **Dependencies** (approved by the user): `httpx` moves from dev-only to runtime;
  `timezonefinder` 9.2 is added, which brings `timezonefinder-data` (ODbL), `numpy` and
  `flatbuffers`; `respx` is added for tests only.
- **Shared plumbing** in `app/integrations/base.py`, so later adapters (Overpass, OSRM,
  Open-Meteo, Frankfurter) reuse it:
  - `get_json` never raises. It retries timeouts, connection errors, 429 and 5xx with
    doubling backoff, gives up at once on other 4xx, and returns `Unavailable(provider,
    reason, message)`.
  - One `httpx.AsyncClient` per process, sending `TravelmetAI/<version> (+CONTACT_EMAIL)`.
  - A per-process `Throttle`, set to one Photon request a second.
- **Cache:** the §11.1 `cache` collection. The key is the SHA-256 of the provider and the
  normalised request. A TTL index on `expires_at` removes old entries, and reads also check
  `expires_at` because MongoDB's TTL sweep runs only about once a minute. Empty results are
  cached; failures are not. A cache error counts as a miss and never breaks a search.
  Geocoding entries live 30 days.
- **Photon request:** `q` (whitespace collapsed, at most 100 characters; under 2 characters
  returns `[]` without a call), `limit` (1–10), `lang=en`, and the layers `city`,
  `locality`, `district`, `county` and `state`. Streets, houses and whole countries are not
  trip destinations. The live check showed Jaipur city filed as a `district`, so that
  layer is needed.
- **Validation:** the GeoJSON is parsed into Pydantic models. Features without a name or
  with out-of-range coordinates are skipped, and duplicate OSM objects are merged. A
  malformed answer becomes `Unavailable("geocoding_unavailable")`, the §17 code for
  "Search is temporarily unavailable".
- **Provenance:** each `Place` has a `SourceRef` (`api_live`, Photon, `verified`, confidence
  `high`, a link to the OSM object, "© OpenStreetMap contributors", ODbL). Its `time_zone`
  is `{value, source}`, where the source is `derived` from the Photon source via the
  timezone-boundary-builder data (ODbL). An unknown zone is `unavailable` with reason
  `no_time_zone`. `SourceRef` itself is a minimal §8.2 model in `app/core/provenance.py`;
  T-112 adds its validators.
- **Time zones:** `TimezoneFinder` takes about 2 s to load, so it loads once per process,
  under a lock, in a worker thread. Each lookup then takes well under a millisecond.

## A-01 findings (Photon)

Read on 2026-12-13 from photon.komoot.io and the komoot/photon README and API docs:

- The public instance allows use "but please be fair - extensive usage will be throttled",
  with no availability guarantee.
- The README says the demo server is okay "in projects where you have very occasional
  searches to make. For anything else, please set up your own instance".
- No numeric rate limit and no User-Agent or attribution requirement is stated. We send
  a User-Agent and credit OpenStreetMap anyway (§8.9, ODbL).

**Consequence:** the public instance is fine for development and a low-traffic demo, as §24
already assumed. The 30-day cache, the throttle and the debounced combobox (T-108) keep
us within the terms. Any real traffic needs a self-hosted Photon, set with
`PHOTON_BASE_URL`; no code change is needed.

## Live check (2026-12-13)

`scripts/check_geocoding.py` against the public instance:
- Kolkata, Jaipur and Singapore each resolved with the right zone (`Asia/Kolkata`,
  `Asia/Kolkata`, `Asia/Singapore`) in 0.4–1.0 s.
- The partial query "jaip" returned Jaipur first.
- Results include namesakes (Singapore, Michigan; Jaipur, West Bengal), so the combobox
  must show region and country.

## Installation note

`timezonefinder` 9.2.0 publishes only a source package for Windows on Python 3.14 (Linux
gets a ready-made wheel, as the Docker build showed). Its C speed-up is optional, so the
source install falls back to pure Python without a compiler. One install attempt stalled
for hours and was stopped; a retry finished normally, which points to a stalled download
rather than a build problem.
