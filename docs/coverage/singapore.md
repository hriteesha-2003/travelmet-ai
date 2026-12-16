# Coverage audit: Singapore

- Run: 2026-12-16 16:44 UTC (`scripts/audit_coverage.py singapore`)
- Result: **PASSED**
- Map tier from OSM counts alone: map_only
- Curated status is set by a person in `data/destinations/singapore.yaml` (`audit.status`) after reading this report (§8.8).

## Checks

| Check | Result | Detail |
| --- | --- | --- |
| Dataset | pass | Schema valid; every value cites a reference. |
| Map data | pass | 1072 attractions and 1959 food places within 10 km (minimum 15 and 15). |
| Fees on the map | warning | 2 of 3 curated fees match a place found on the map; not found: Flower Dome and Cloud Forest. |
| Routes | pass | Road routes from OSRM. |
| Currency | pass | 1 SGD = 70.697 INR (ECB reference rate, 2026-12-16). |
| Curated values | pass | 5 values unavailable; the budget reports them as unknown. |

## Map data

Source: OpenStreetMap, retrieved 2026-12-16 16:44 UTC. © OpenStreetMap contributors (ODbL).

| Category | Places |
| --- | --- |
| attraction | 1072 |
| food | 1959 |
| stay | 550 |

- Attractions with a `wikidata` tag: 22%
- Attractions with `opening_hours`: 14%

Attractions by kind: park 347, mall 168, attraction 135, place_of_worship 90, garden 72, museum 57, gallery 47, marketplace 44, ruins 25, tomb 21, viewpoint 21, monument 9, castle 7, memorial 7, nature_reserve 6, theme_park 6, fort 5, aquarium 3, archaeological_site 1, city_gate 1.

## Sample routes

- Centre → OCBC Skyway: 6.0 km, 9 min by car
- Centre → Singapore Botanic Gardens: 6.9 km, 10 min by car

## Curated values unavailable

- breakfast budget (no_public_source)
- breakfast mid_range (no_public_source)
- breakfast premium (no_public_source)
- lunch premium (no_public_source)
- dinner premium (no_public_source)
