# Demo trips (DISC-04, T-131)

The read-only demo account shows the trips recorded here. Each `<slug>.json` is one
real run of the planner, saved as the API returned it: the trip and its approved
version, with every place, route, forecast, price and source the pipeline found.
Nothing here is written or edited by hand. `scripts/seed_demo.py --check` (in CI)
refuses a file that isn't an approved generation of its own trip.

To record them, with the whole stack running (API, worker, MongoDB, Redis, an LLM)
and the destinations seeded, from `apps/api`:

```powershell
.venv\Scripts\python scripts\record_demo.py
```

Read each file before committing it, then load them into the demo account:

```powershell
.venv\Scripts\python scripts\seed_demo.py
```

Recordings keep the dates and the facts of the day they were made. Re-record to
refresh them; don't edit dates or prices by hand.
