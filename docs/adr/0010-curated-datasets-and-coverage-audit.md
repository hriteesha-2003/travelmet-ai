# ADR 0010: Curated datasets with cited values, and the coverage audit

- Status: accepted (2026-12-16), T-116
- Relates to: DATA-07, DATA-10, §8.2, §8.4–8.8, A-15

## Decision

- **Format.** One YAML file per destination in `data/destinations/<slug>.yaml`, plus
  `_defaults.yaml` (shared visit durations). Validated by Pydantic
  (`app/modules/destinations/dataset.py`); unknown fields are refused, so a typo
  cannot silently drop a price. PyYAML (already installed with uvicorn) became a
  direct dependency, with the user's approval.
- **Every value cites a ref.** Each section, and each fee, lists ref ids. Each ref has
  a URL, the date it was read and what it supports. Loading fails on a missing ref,
  an unused ref, a duplicate id, or a price that cites an estimate. CI runs
  `scripts/seed_destinations.py --check` and the dataset tests.
- **No guessing.** A value no reference supports is written
  `{unavailable: <reason>}`; the budget will report it as unknown (§8.5). Only visit
  durations may cite an `estimate` ref (no URL): they are labelled "Typical" and no
  price rests on them.
- **Values.** Amounts are in the local currency, exact decimals (stored as strings in
  MongoDB). A range is low/typical/high; one published price is written as a single
  number. With several sources, low and high are the lowest and highest, and typical
  is their median. Stay tiers map to star classes: budget = 3-star, mid-range =
  4-star, premium = 5-star. Meals: budget = Numbeo's "inexpensive restaurant" meal,
  mid-range = half of its "meal for two, mid-range". Fees have separate
  domestic (citizens/residents) and foreign rates and are keyed by OSM ids; one
  ticket may cover several objects (e.g. both Singapore domes).
- **Audit.** `scripts/audit_coverage.py` fetches OSM places, sample OSRM routes and the
  FX rate live, and writes `docs/coverage/<slug>.md`: counts, wikidata and
  opening-hours shares, fees found on the map, unavailable values. Map minimums,
  road routing and currency support are blocking; unmatched fees and unavailable
  values are warnings. **The audit never marks a destination Curated.** A person sets
  `audit.status: passed` after reading the report (§8.8 step 5). Until then the
  dataset is seeded with tier `map_only`.
- **Seeding.** `scripts/seed_destinations.py` validates every file before writing any,
  then replaces each destination's document by slug, so it can be run repeatedly.

## First results (16 Dec 2026)

All three pass the audit: Jaipur 328 attractions / 261 food places, Kolkata 556 / 505,
Singapore 1,072 / 1,959.

Known gaps:
- No public source found for breakfast or premium-tier meals.
- The City Palace foreign fee was not readable.
- Jaipur hotels come from one source.
- Singapore 4- and 5-star hotels come from one sample, and its 3-star prices are
  converted from USD at the ECB rate.
- Jaipur monument fees are from a news report of the 1 Jan 2026 Gazette order, not
  the order itself.
- The Singapore domes are tagged only as buildings in OSM.
- Singapore Zoo is outside the 10 km area.

The datasets are marked as a first draft for the developer to check, and their audit
status stays `pending` until then.
