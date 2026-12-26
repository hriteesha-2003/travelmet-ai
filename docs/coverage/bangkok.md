# Coverage audit: Bangkok

- Run: 2026-12-26 05:54 UTC (`scripts/audit_coverage.py bangkok`)
- Result: **PASSED**
- Map tier from OSM counts alone: map_only
- Curated status is set by a person in `data/destinations/bangkok.yaml` (`audit.status`) after reading this report (§8.8).

## Checks

| Check | Result | Detail |
| --- | --- | --- |
| Dataset | pass | Schema valid; every value cites a reference. |
| Map data | pass | 1325 attractions and 1961 food places within 10 km (minimum 15 and 15). |
| Fees on the map | pass | 4 of 4 curated fees match a place found on the map. |
| Routes | pass | Road routes from OSRM. |
| Currency | pass | 1 THB = 2.7394 INR (ECB reference rate, 2026-12-24). |
| Curated values | pass | 7 values unavailable; the budget reports them as unknown. |

## Map data

Source: OpenStreetMap, retrieved 2026-12-26 05:54 UTC. © OpenStreetMap contributors (ODbL).

| Category | Places |
| --- | --- |
| attraction | 1325 |
| food | 1961 |
| stay | 983 |

- Attractions with a `wikidata` tag: 44%
- Attractions with `opening_hours`: 10%

Attractions by kind: place_of_worship 408, mall 173, marketplace 163, park 143, garden 112, museum 96, attraction 62, castle 48, gallery 40, monument 40, viewpoint 12, tomb 10, archaeological_site 5, memorial 4, fort 3, ruins 3, aquarium 1, city_gate 1, zoo 1.

## Sample routes

- Centre → Grand Palace and Wat Phra Kaew: 2.9 km, 6 min by car
- Centre → Wat Pho: 3.2 km, 7 min by car
- Centre → Jim Thompson House: 2.5 km, 5 min by car
- Centre → Bangkok National Museum: 3.0 km, 6 min by car

## Curated values unavailable

- breakfast budget (no_public_source)
- breakfast mid_range (no_public_source)
- breakfast premium (no_public_source)
- lunch premium (no_public_source)
- dinner premium (no_public_source)
- Wat Pho domestic fee (no_public_source)
- Bangkok National Museum domestic fee (no_public_source)
