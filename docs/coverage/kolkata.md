# Coverage audit: Kolkata

- Run: 2026-12-16 16:41 UTC (`scripts/audit_coverage.py kolkata`)
- Result: **PASSED**
- Map tier from OSM counts alone: map_only
- Curated status is set by a person in `data/destinations/kolkata.yaml` (`audit.status`) after reading this report (§8.8).

## Checks

| Check | Result | Detail |
| --- | --- | --- |
| Dataset | pass | Schema valid; every value cites a reference. |
| Map data | pass | 556 attractions and 505 food places within 10 km (minimum 15 and 15). |
| Fees on the map | pass | 4 of 4 curated fees match a place found on the map. |
| Routes | pass | Road routes from OSRM. |
| Currency | pass | 1 INR = 0.010858 USD (ECB reference rate, 2026-12-16). |
| Curated values | pass | 5 values unavailable; the budget reports them as unknown. |

## Map data

Source: OpenStreetMap, retrieved 2026-12-16 16:41 UTC. © OpenStreetMap contributors (ODbL).

| Category | Places |
| --- | --- |
| attraction | 556 |
| food | 505 |
| stay | 231 |

- Attractions with a `wikidata` tag: 8%
- Attractions with `opening_hours`: 12%

Attractions by kind: park 383, marketplace 36, attraction 29, mall 29, museum 27, place_of_worship 13, city_gate 11, monument 9, garden 5, castle 2, gallery 2, nature_reserve 2, theme_park 2, tomb 2, aquarium 1, fort 1, memorial 1, zoo 1.

## Sample routes

- Centre → Victoria Memorial (museum): 5.0 km, 9 min by car
- Centre → Victoria Memorial gardens: 5.0 km, 9 min by car
- Centre → Indian Museum: 3.2 km, 6 min by car
- Centre → Birla Industrial & Technological Museum: 5.6 km, 10 min by car

## Curated values unavailable

- breakfast budget (no_public_source)
- breakfast mid_range (no_public_source)
- breakfast premium (no_public_source)
- lunch premium (no_public_source)
- dinner premium (no_public_source)
