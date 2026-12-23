# ADR 0021: The Budget view, and totals that are the sum of their lines

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §8.5 (cost formulas), §8.7 (Map-only), §14 (range value,
  completeness note, SourceBadge), §15 S8, S9; BUD-01, BUD-02, BUD-03, BUD-07;
  task T-129; ADRs 0016, 0019, 0020

## Context

T-129 builds S9, the Budget view. Its check is that the UI's totals equal the
backend's. The budget is calculated in Python (CLAUDE.md, §6), and the version
carries:
- the totals: typical, low, high, per person, remaining, utilisation and the
  unknown count;
- one line per §8.5 category, each a `{value, source}` with its formula's inputs;
- `fx`, the rate and date used for conversion.

S9 is described twice in the blueprint:
- The screen table (§15) lists "big total vs budget, utilisation ring, category
  bars, per-day table, source legend, cheaper-swap suggestions".
- The S9 paragraph, which gives the P0 content, lists "typical total with range,
  per person, remaining, utilisation ring, category bars, completeness note, FX
  rate and date, and the source of each line".

Two problems came up while building it:
- **The golden fixtures' budgets didn't add up.**
  - They had no buffer line, though the builder always writes one.
  - The lines had no ranges, yet the totals had one.
  - The activities line was the per-person fee sum, not fee × travellers.
  - The needs-review total didn't match its lines at all.
  - A view that shows these numbers as they are would have shown a breakdown that
    contradicts its total.
- **With currency conversion, the saved total could differ from its lines by a
  minor unit.** `version.py` converted each line and the unconverted total
  separately, rounding each. A new assertion in the save tests showed a USD trip
  whose low total was $279.29 while its lines summed to $279.30. The critic
  converted the total the same separate way.

## Decision

### Backend: the total is the sum of its lines, in the trip's currency

- **`budget.total_in(found, currency, rate)` converts each line, then adds them.**
  The saved budget (`version.py`) and the critic's budget check (`critic.py`) both
  use it. So the breakdown, the total and the critic agree to the minor unit.
- In the destination's own currency nothing changes: the total is `found.total`.
- New tests:
  - a unit test with amounts where the two ways of rounding differ;
  - the USD save test now asserts that low, typical and high each equal their
    lines' sum.

### Fixtures: rebuilt with the builder's rules

- **Both golden fixtures' budgets were recomputed by script with §8.5's rules.**
  - Each line has a low–high range, the formula name `version.py` writes, and its
    inputs: the cost index, plus OSRM for transport.
  - Activities are fee × 2 travellers.
  - The buffer is 10% of the other lines.
  - The totals are the lines' sum. Per person, remaining and utilisation are
    against INR 50,000, as the web's `jaipurTrip`.
- **The needs-review budget issue now uses the critic's own wording:** "The typical
  cost, about INR 56,650, is over the budget of INR 50,000".
- **A new API contract test, `test_fixture_budgets_add_up_as_the_builder_makes_them`,
  keeps both fixtures to these rules.** The web tests render the fixtures, so they
  can no longer drift from what the backend would save.

### The Budget view (`features/budget/BudgetView.tsx`)

- **Every number is the version's.** The view adds nothing up. Each amount carries
  `data-minor`, the minor units the API sent. The T-129 check reads those back for
  both fixtures, and checks that the lines shown sum to the total shown.
- **The total:**
  - the typical total in the display face, with its range in smaller text (§14);
  - the totals' source badge;
  - the completeness note under it: "2 items have unknown costs, not included".
- **Per person** (with the traveller count), **your budget**, and **left** or
  **over by**. Over budget is said in words, not shown by colour alone.
- **The utilisation ring** is an SVG `role="meter"`, moss within budget and coral
  over. It caps its arc at 100%, while its value and text say "113%". Without a
  rate there is no ring, and "Left" says the budget can't be compared.
- **One bar per §8.5 line (BUD-01, BUD-03):**
  - the amount and range;
  - its status in words ("Estimated");
  - its source badge;
  - the formula, from the source's name without the "Calculated:" the badge
    already says;
  - "Based on", one badge per input, so each input's full SourceRef is a focus
    away.
  - A line with nothing priced shows "— Unavailable" and its reason, with no bar,
    never a zero.
- **Conversion (S9 "FX rate and date"):**
  - with a rate: "1 INR = 0.01198 USD, the rate of …", with its source;
  - with none: says the conversion was unavailable;
  - same currency: "nothing was converted".
- **A legend** explains the four labels the view uses: Calculated, Estimate,
  Provider and Unavailable. It uses a tooltip-less `SourcePill` with the same look
  as `SourceBadge`.
- **Map-only (§8.7):** "We can't estimate this trip's cost", and no number.

### Not in T-129

- **The per-day table and cheaper-swap suggestions are left out.** They appear in
  the §15 screen table but not in the S9 P0 paragraph.
  - Cheaper swaps are BUD-05, which is P1.
  - A per-day table needs per-day amounts from Python. Splitting the totals in the
    browser would be the browser doing budget arithmetic. If it is wanted, the
    budget module should return per-day lines.
- **A second currency for display is BUD-06 (P2).**

### The workspace

- **Views:** Itinerary · Map · Budget on smaller screens. On desktop the days stay
  on the left, and the switch picks Map or Budget for the right column (S8 "Tabs:
  Itinerary · Map · Budget").
- **The header's BudgetMeter has "See the breakdown"**, which opens the Budget view.
- **The meter writes the trip's budget with the same `money()` as every other
  amount** ("₹50,000"). It used to use the trip-card format ("₹50,000.00"), which
  disagreed with the Budget view.
- **The days panel is hidden with the `hidden` attribute, not a class.** Tailwind's
  preflight enforces it, assistive tech honours it, and jsdom can see it.

## Consequences

- What a user sees in the breakdown always adds up to the total, in any currency,
  and the critic judges the same total.
- Versions saved before this change may differ from their lines by a minor unit
  when converted. Nothing validates that, so they still load.
- The fixture totals changed (proposed: ₹36,850, 74%; needs review: ₹56,650,
  113%), and the T-127 header test and snapshot were updated to match.
- Tests that wait for the lazy map chunk allow 5 s. Under the full parallel suite
  its first import passed the 1 s default once.
