# ADR 0078: Web prices for destinations with no price index

- Status: accepted
- Date: 2026-12-28
- Changes: D-09, §8.2, §8.7 (Map-only costs)
- Related: TRIP-08, TRIP-09, PLAN-03, BUD-01, ITIN-11; ADR 0009, 0010

## Context

Only the curated cities had prices, so a plan anywhere else could not say what it costs.
The owner wants any destination to get an estimate from current prices. No free hotel
price API is left (Amadeus Self-Service closed in July 2026, and Google Hotels has none),
but travel pages state typical prices.

## Decision

- **Search**: Tavily (`TAVILY_API_KEY`), in the `estimate_costs` step, only for a trip with
  no curated index and none of the traveller's own figures (TRIP-09), which come first.
  Three searches (stay, meals, getting around) and up to 5 for the entry fees of the
  sights most likely to sell tickets. Answers are cached `WEB_PRICES_CACHE_DAYS` (7).
  Queries hold the destination, the sight and the price wanted, nothing about the traveller.
- **Reading, by rule** (app/planning/web_prices.py): an amount counts only if it is in the
  destination's currency and the words beside it say it is the price asked for. "From"
  prices, child tickets and town transfers are refused. A doubtful price is left out.
- **Combining**: one price per site; with three or more, those over 3 times off the
  median are dropped; low and high are the extremes and typical is the median.
- **Source**: type `web`, always `estimated`, confidence `medium` (2+ sites) or `low`, with
  every page's link shown under the budget line.
- **Taxis**: a fare needs its starting fare and its price per km. Otherwise a car hired by
  the day is counted once per vehicle on each day with rides.
- The version keeps its `web_rates`, so an edit uses the same prices.

## Alternatives

- **A model reads the pages** (approved by the owner as a second LLM node). Tried with
  qwen3:4b on Darjeeling: every amount was really on its page, but most labels were wrong
  (a town transfer as a fare per km, a hotel room as a meal), and it took 5 minutes. The
  rules take about 2 seconds and are tested on the same lines, so PLAN-03 stands.
- **Google Search grounding (Gemini)**: needs a paid project and ties prices to one model.

## Consequences

- These are typical prices, not live room rates or offers, and pages can be out of date.
- The rules read English. Countries whose currency has no published rate (ADR 0005's list),
  such as Vietnam or Nepal, are searched in US dollars.
- About 8 searches for a new destination, so roughly 125 a month on the free plan's 1,000.
  Past that, or with Tavily down, plans have no prices, as before.
- Breakfast has no search and stays an unknown item.
