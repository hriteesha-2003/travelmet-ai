# ADR 0067: Mumbai and Bangkok, added through the audit

- Status: accepted
- Date: 2026-12-26
- Related: blueprint §8.4, §8.6, §8.7, §8.8, §19, DATA-07, DATA-10; task T-413;
  ADRs 0009 (coverage tiers), 0010 (curated datasets and the audit), 0026 (the
  evaluation dataset), 0055 (long trips behind an evaluation gate)

## Context

§8.6 names Mumbai and Bangkok as the candidates for more destinations, and makes a
4th and 5th optional in M5 (T-413). §8.8 is the process: run the coverage audit and
save its report; write the dataset with references; let CI validate it and the seed
command load it; add three evaluation requests; then mark it Curated, with no code
change. T-413's check: "Audit, dataset and 3 evaluation cases each". The developer
chose these two cities, and asked that a person approve them before they count as
Curated.

## Decision

- **Both datasets are drafts until a person approves them.** `audit.status` is
  `pending`, so each counts as Map-only. Its trips are planned without prices, and it
  isn't offered as a supported destination. Approving it is §8.8 step 5. A person
  reads the coverage report and the references, sets `passed`, and seeds again.
- **Each centre covers the point a search returns, not just the sights.** A trip
  counts as Curated when the geocoded point lies within the radius of a dataset's
  centre. Photon puts "Mumbai" at 19.055, 72.869 (near Sion), 14 km north of the
  Fort area. So Mumbai's centre is the middle of the island city (Parel, 18.985,
  72.840). The usual 10 km then reaches Colaba (9 km), the Gateway of India (7 km),
  Bandra (7 km) and that point (8 km). Bangkok's centre (13.750, 100.510) lies
  between the old town and Siam. It is 1.8 km from Photon's point, and its radius
  reaches Sukhumvit and Chatuchak.
- **Every value rests on a page that was read, and is unavailable where none was.**
  - Hotels: aggregators' average nightly prices by star class. low = the lowest
    average, high = the highest, typical = their median, as for Kolkata. KAYAK and
    HotelsCombined belong to one group, and their Mumbai figures match, so they count
    once. Bangkok's averages are published in USD and converted at the ECB rate.
  - Meals and the typical local fares come from Numbeo. Official tariffs set the low
    end: Mumbai's taxi fares from 1 Sep 2026, BEST buses, Metro Line 3; Bangkok's
    taxi meter (2023, still in force while a new structure awaits the Cabinet) and
    the MRT Blue Line from 3 Jul 2026.
  - Bangkok's Numbeo "taxi 1 km" (40 baht) is about six times the meter's per-km rate
    (6.50), so it isn't used.
  - Fees come from each sight's own page where it could be read. Where it couldn't,
    a city guide or a newspaper supplies the fee, and the note says which.
  - No fee is given where nothing readable supports one: CSMVS (its site shows prices
    only in a browser, and travel sites disagree), the Dr. Bhau Daji Lad Museum, the
    Taraporewala Aquarium and Wat Arun. A visit there counts as unknown in the budget,
    as it would anywhere without a fee.
  - Wat Pho's and the Bangkok National Museum's rates for Thai visitors, and the
    Byculla zoo's for foreign ones, are unavailable. The budget uses the higher known
    rate, so a sight with one known rate is still priced.
  - No day pass: Mumbai's BEST pass covers buses only, and Bangkok's BTS pass the
    Skytrain only. A day pass caps a day's transit spending, so either would cap
    metro rides wrongly. Mumbai has no auto-rickshaw fare, because autos may not ply
    in most of its area.
- **The fees' OSM ids are the ones the app's own places adapter returns** around each
  centre. So the audit's "Fees on the map" check and the planner see the same places.
- **Their evaluation cases are a suite of their own:** E34–E39 in
  `eval/added-destinations.yaml`, run with `--suite added`. As with the long-trip
  suite, the cases are never part of "all", so the §19.2 baseline stays comparable.
  The runner skips a destination that isn't marked Curated yet. Planned as Map-only,
  its budget checks would fail for a reason that isn't the plan's. The six cases
  cover a baseline, a family room count, a tight budget on public transport, FX to
  INR, ticketed sights, and a tight budget that forces swaps.

## Consequences

- T-413's check is met as far as it can be before approval. Both audits passed on live
  data (Mumbai: 384 attractions and 821 food places within 10 km; Bangkok: 1,325 and
  1,961), and the reports are in `docs/coverage/`. Both datasets load, and each has
  three cases.
- **Approving a destination:**
  1. Read `docs/coverage/<slug>.md` and the references in its file.
  2. Set `audit.status: passed`, and say who approved it, and when, in `reviewer`.
  3. Run `scripts/seed_destinations.py`.
  4. Record its fixtures, then run `run_eval.py --suite added` with a model.
- Neither city has run through a model yet: no model runs where this was written.
- The values are a snapshot, read on 26 Dec 2026. Like the launch datasets, they
  need the six-monthly review (§8.2).
- The weakest values are named in each file's notes:
  - Bangkok's 4- and 5-star rates rest on KAYAK alone, whose pages disagree on 4-star.
  - The Bangkok National Museum's fee comes from a city guide.
  - The Byculla zoo's comes from a newspaper guide that calls it approximate.
