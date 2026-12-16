# ADR 0008: Weather from Open-Meteo: forecast, 10-year average, or unavailable

- Status: accepted (2026-12-16), T-115
- Relates to: DATA-05, ITIN-11, AC-09, D-12, §8.3, §9.2, §11.1, §13.3, E08, E12, E22

## Context

DATA-05: a forecast inside the provider's window, a labelled historical average for the
same dates beyond it, and unavailable if both fail. §8.3 asked to verify the window and
the terms.

## What we found (checked 2026-12-16)

- Forecast API: `forecast_days` 0–16, default 7. Up to 16 days.
- Archive API (archive-api.open-meteo.com): data from 1940, about 5 days' delay, and
  **no precipitation probability**, only precipitation sums.
- Terms: the free API is for **non-commercial use only** (subscriptions or ads count as
  commercial), under 10,000 calls a day, 5,000 an hour and 600 a minute. Data is CC BY
  4.0; credit "Weather data by Open-Meteo.com" linked to open-meteo.com wherever shown.
- Live check (Jaipur): forecast and archive answered in about 2 s; one call needed a
  retry.

## Decision

- `app/integrations/weather.py`: `OpenMeteoWeather.for_dates(lat, lon, tz, start, end)`
  returns one `DayWeather` per date (`value` + `source`), and never raises.
- **Window**: today to today + 15 days, counted in the destination's time zone.
- **Forecast** days: `api_live`, status `forecast`, confidence high; max/min °C, the
  chance of precipitation, precipitation mm, WMO code and its plain-words summary.
- **Historical** days (beyond the window, or when the forecast fails or lacks a day):
  one archive request covering the same dates in each of the previous 10 years. Means of
  max/min °C and precipitation; `rain_prob` = share of those years with at least 1 mm
  that day (the archive has no probabilities); the most common WMO code. Source:
  `derived`, "Typical for these dates (10-year average)", status `historical`,
  confidence medium, with the archive as `inputs`. 29 February uses the 28th in other
  years. Fewer than 5 usable years: unavailable rather than a thin average.
- **Unavailable**: when both fail, `value=None` and an `unavailable` source with reason
  `weather_unavailable`; the job continues (E22).
- **Cache** (§11.1): forecasts 3 hours, archive answers 30 days. The cache entry keeps
  when Open-Meteo sent the data, so a cached forecast shows its real `retrieved_at`.
  Failures and corrupt entries are not reused.
- Timeout 8 s, 2 retries (§13.3). Coordinates rounded to 3 decimals (about 100 m).

## Consequences

- The UI must show "Weather data by Open-Meteo.com" with a link wherever weather appears
  (T-127, T-128).
- **Commercial use needs a paid Open-Meteo plan** (or another provider). Fine for this
  project now; revisit before any launch with subscriptions or ads (§21).
