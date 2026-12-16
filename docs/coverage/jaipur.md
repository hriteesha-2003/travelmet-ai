# Coverage audit: Jaipur

- Run: 2026-12-16 16:41 UTC (`scripts/audit_coverage.py jaipur`)
- Result: **PASSED**
- Map tier from OSM counts alone: map_only
- Curated status is set by a person in `data/destinations/jaipur.yaml` (`audit.status`) after reading this report (§8.8).

## Checks

| Check | Result | Detail |
| --- | --- | --- |
| Dataset | pass | Schema valid; every value cites a reference. |
| Map data | pass | 328 attractions and 261 food places within 10 km (minimum 15 and 15). |
| Fees on the map | pass | 5 of 5 curated fees match a place found on the map. |
| Routes | pass | Road routes from OSRM. |
| Currency | pass | 1 INR = 0.010858 USD (ECB reference rate, 2026-12-16). |
| Curated values | pass | 6 values unavailable; the budget reports them as unknown. |

## Map data

Source: OpenStreetMap, retrieved 2026-12-16 16:41 UTC. © OpenStreetMap contributors (ODbL).

| Category | Places |
| --- | --- |
| attraction | 328 |
| food | 261 |
| stay | 215 |

- Attractions with a `wikidata` tag: 5%
- Attractions with `opening_hours`: 13%

Attractions by kind: park 208, mall 23, garden 18, marketplace 16, attraction 13, monument 8, museum 8, viewpoint 8, castle 6, tomb 6, city_gate 5, fort 2, gallery 2, archaeological_site 1, nature_reserve 1, place_of_worship 1, theme_park 1, zoo 1.

## Sample routes

- Centre → Amber Fort: 14.0 km, 17 min by car
- Centre → Hawa Mahal: 5.0 km, 5 min by car
- Centre → Jantar Mantar: 4.8 km, 6 min by car
- Centre → Albert Hall Museum: 4.1 km, 4 min by car

## Curated values unavailable

- breakfast budget (no_public_source)
- breakfast mid_range (no_public_source)
- breakfast premium (no_public_source)
- lunch premium (no_public_source)
- dinner premium (no_public_source)
- City Palace foreign fee (no_public_source)
