# ADR 0015: The deterministic critic, auto-fix and revision routing

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.3, §8.5, §10.4, §10.5, §10.6, §17, §S6; PLAN-06, PLAN-08,
  PLAN-14; task T-124; evaluation cases E13, E24–E30; ADRs 0013, 0014

## Context

T-124 adds the `validate` node and the loop back to the Planner. The critic must
detect, fix or flag every check in §10.4 (PLAN-06, AC-06). It must fix what it can
before any LLM revision (PLAN-14). It may re-plan only the affected days, with at
most 3 Planner attempts and 6 LLM calls (§10.5). Saving the result as `needs_review`
is T-125's job (PLAN-08); T-124 hands it the draft and its issues. T-124's check:
fixtures for every check in §10.4.

## Decision

### The graph

```
… → cluster_days → planner ⇄ validate → (T-125: save_version)
```

- After `planner`: a good answer goes to `validate`. An answer that broke the schema
  even after its one repair uses up the attempt (§17). The Planner then tries again
  while fewer than 3 attempts have run; otherwise the last checked draft goes on.
  With no draft at all after attempt 3, the job fails `llm_invalid_output` (E25).
- After `validate`: if critical findings name days a revision could change, and
  fewer than 3 attempts have run, those days go back to the Planner. Otherwise the
  plan goes on with its issues.
- The state gains `attempts` (made, invalid, whether the last answer was good) and
  `issues` (findings, fixes and the days to re-plan). Both are on the checkpointer's
  allowlist.

### No I/O in validate

- `cluster_days` now also asks OSRM for one road table per day, covering the day's
  offered sights and then its places to eat. It stores the table in
  `DayCluster.routes`. A run makes 1 + days routing calls instead of 1.
- The critic and the budget read legs from those tables (`app/planning/travel.py`).
  A pair no table holds, such as a stop the Planner moved to another day, gets the
  routing adapter's straight-line estimate, labelled approximate. So validation
  can't fail on a service (§10.2), and a resumed run measures the same legs.

### The critic (`app/planning/critic.py`)

- **Pure**: no I/O, no clock, no randomness. `review(draft, facts)` auto-fixes, then
  runs every check again on the result.
- **Fixes run in this order**, each only on the days its check flags:
  1. duplicates: remove the later visit;
  2. why lines: template;
  3. budget: swap a sight;
  4. start times: recompute;
  5. travel: reorder;
  6. meals: insert one;
  7. opening hours: shift a stop;
  8. schedule: move a stop, else drop a sight.

  Removing and swapping come before timing, because they change the day's
  durations. The drop comes last, as the fix of last resort. A reorder or a move is
  kept only when its check improves.
- **What is measured**:
  - A day's visit time counts its sights. Meals are not activities, as in the pace
    rules.
  - Travel counts every leg, meals included.
  - Active time is the two together.
- **Per check** (starting values in `app/planning/rules.py`, tuned in §19):

| Check | Finding | Auto-fix |
| --- | --- | --- |
| Invalid place id | critical, per stop | none: re-plan the day |
| Schema | at read time (ADR 0014): one repair, then the attempt is used | none |
| Consistency | critical: a missing day; overlapping times only if left after the fix | recompute start times: sort, then each stop after the last one ends plus travel, on a 5-minute step; relabel the slot from its time (afternoon from 12:00, evening from 17:00) |
| Duplicate | critical | remove the later visit |
| Budget | critical: typical total > budget | swap the costliest paid sight for a cheaper unused one of the same interest from the same day's cluster; never the stay tier |
| Feasibility | critical: visit + travel > pace maximum + 60, or a stop outside 08:00–22:00 | move into the window; else drop the lowest-scored sight (the later one on a tie), never a day's last sight |
| Travel | warning > 30% of active time; critical > 50%; warning for any leg over 60 min | reorder the sights between meals by nearest neighbour on the day's table |
| Opening hours | critical: closed that weekday, or the visit doesn't fit; info "not verified" when unparsed, one per day | shift within the day to the nearest window that fits |
| Meals | warning: a day without lunch (11:30–15:00) or dinner (18:00–22:00) | insert the nearest unused place to eat from the day's cluster, at 13:00 or 19:30 |
| Why line | warning: tag not a trip interest; digits, currency words or symbols, a link, or a superlative | "Fits your interest in {tag}"; meals and inserted stops get their own template lines |

- **Revisions**: the days with critical findings are re-planned. For the budget,
  those are the days with a paid sight or a fare.
- **A budget below the tier's minimum is not revised** (E13). The minimum is stay +
  food + buffer, which no choice of sights changes. The finding states it: "Even
  with free sights and no fares, this trip costs about INR 23,093 at the mid-range
  stay tier, above the budget of INR 10,000". T-125 saves the plan as
  `needs_review`.
- No prices (Map-only) or no exchange rate: the budget isn't checked, and an info
  finding says so (§8.7).

### The budget (`app/planning/budget.py`, §8.5)

- Minor units, low / typical / high, in the destination's currency. It is converted
  to the trip's currency only to compare.
- Stay: nights × rooms × the tier's nightly rate. Nights = trip days, because every
  planned day ends in the city. Rooms = ceil(travellers ÷ the dataset's room
  occupancy).
- Food: travellers × days × each meal of the tier.
- Transport, per leg:
  - walked: free;
  - taxi: priced per vehicle, ceil(travellers ÷ 4), by the fare rule and road
    distance;
  - transit: a fare per traveller, capped per day by the day pass when there is one.
- Activities: each sight's entry fee × travellers. Where domestic and foreign fees
  differ, the higher is used (ADR 0013's resident question is still open).
- Buffer: 10% of the known subtotal. A price that is unavailable is counted as
  unknown, never guessed.

### Opening hours (`app/planning/hours.py`)

- A small parser for the common OSM subset, with no dependency:
  - `24/7`;
  - weekday selectors, including ranges that wrap the week;
  - time ranges, including split hours and closing after midnight;
  - `off`/`closed`;
  - later rules replacing earlier ones.

  A day no rule names is closed. Holidays are ignored, because the trip doesn't
  know them.
- Anything else (months, dates, sunrise, open ends, comments) is "not verified"
  (info), never guessed.

### The revision request (`app/planning/prompt.py`)

- It has the same payload, holding only the days to re-plan. It adds `issues`: the
  critical findings for those days and for the whole trip, as `{day, check,
  message}`. The allowlist test covers the new field.
- Places used on the kept days are left out of the offered lists, so a revision
  can't duplicate them. They are removed before the 12/6 caps.
- The system prompt says a request with `issues` revises an earlier plan. The answer
  replaces only the days asked for, keeping the first copy of each. Each day
  records the attempt that wrote it.

### Progress (§S6)

- planner:
  - "Drafting your itinerary", then "Draft ready", or "Draft ready (attempt 2)" for
    a revision;
  - "The draft didn't come out right; trying again" for an invalid answer;
  - "Couldn't improve the draft; keeping the last one" when attempts run out.
- validate: "Checking budget, timing and routes", then "{n} issues fixed
  automatically". The counts of fixes, critical findings, warnings, info findings
  and days to re-plan go in the event data.

## Consequences

- The expected path is unchanged: 1 LLM call. A clean run now leaves 8 checkpoint
  documents.
- The worst case is 3 attempts × 2 calls = 6 LLM calls (tested). The routing calls
  grow from 1 to 1 + days, and all run before the Planner.
- Every check has a failing fixture and, where §10.4 gives one, a fix fixture:
  - tests/unit/test_planning_critic.py;
  - test_planning_hours.py;
  - test_planning_budget.py;
  - test_planning_revisions.py (the routing, through the real graph).
- Pinning is P1. Until then every activity counts as non-pinned for swaps and drops.
- **Open, for E26**: an answer with an unknown id is rejected at read time (ADR
  0014). If every attempt does that, the job fails `llm_invalid_output` instead of
  being saved as `needs_review`. A later draft that keeps a bad id still gets the
  critic's re-plan. Revisit if the evaluation shows models repeating unknown ids.
