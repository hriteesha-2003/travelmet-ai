# Coverage audit: Mumbai

- Run: 2026-12-26 05:54 UTC (`scripts/audit_coverage.py mumbai`)
- Result: **PASSED**
- Map tier from OSM counts alone: map_only
- Curated status is set by a person in `data/destinations/mumbai.yaml` (`audit.status`) after reading this report (§8.8).

## Checks

| Check | Result | Detail |
| --- | --- | --- |
| Dataset | pass | Schema valid; every value cites a reference. |
| Map data | pass | 384 attractions and 821 food places within 10 km (minimum 15 and 15). |
| Fees on the map | pass | 2 of 2 curated fees match a place found on the map. |
| Routes | pass | Road routes from OSRM. |
| Currency | pass | 1 INR = 0.010765 USD (ECB reference rate, 2026-12-24). |
| Curated values | pass | 6 values unavailable; the budget reports them as unknown. |

## Map data

Source: OpenStreetMap, retrieved 2026-12-26 05:54 UTC. © OpenStreetMap contributors (ODbL).

| Category | Places |
| --- | --- |
| attraction | 384 |
| food | 821 |
| stay | 163 |

- Attractions with a `wikidata` tag: 11%
- Attractions with `opening_hours`: 17%

Attractions by kind: park 202, marketplace 35, garden 26, monument 23, attraction 15, mall 15, gallery 13, museum 13, place_of_worship 12, castle 9, fort 6, ruins 4, viewpoint 4, city_gate 2, aquarium 1, memorial 1, nature_reserve 1, theme_park 1, zoo 1.

## Sample routes

- Centre → Nehru Science Centre: 5.2 km, 8 min by car
- Centre → Veermata Jijabai Bhosale Zoo (Rani Baug): 1.6 km, 3 min by car

## Curated values unavailable

- breakfast budget (no_public_source)
- breakfast mid_range (no_public_source)
- breakfast premium (no_public_source)
- lunch premium (no_public_source)
- dinner premium (no_public_source)
- Veermata Jijabai Bhosale Zoo (Rani Baug) foreign fee (no_public_source)
