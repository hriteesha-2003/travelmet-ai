# ADR 0054: The traveller's own cost estimates for Map-only places

- Status: accepted
- Date: 2026-12-24
- Related: blueprint TRIP-09, §8.5, §8.7, §14, S5, S9; task T-214; ADRs 0013, 0052

## Context

TRIP-09: for Map-only destinations, the user may enter their own cost assumptions
(nightly stay, daily food, daily transport), stored as `user_input`. T-214's check: the
budget shows `user_input` lines. Until now a Map-only trip had no budget at all:
"cannot estimate" (§8.7).

## Decision

- **On the trip.** `cost_assumptions` is optional on create, update and read:
  - `stay_per_night_minor` (the whole group), `food_per_person_day_minor` and
    `transport_per_day_minor` (the whole group), each optional, at least one given;
  - all in minor units of the trip's budget currency, so no conversion and no rate.
  - A Curated destination refuses them (422 `assumptions_not_needed`): it is priced
    from its cost index. A trip moved to a Curated place drops the saved ones. `null`
    on update clears them.
  - They are a plan input (ADR 0052): changing them marks the plan out of date.
- **The budget.** The costs step turns them into `user_input` facts ("Your estimate:
  Stay per night × days", status `estimated`). `budget.assumed` adds them up:
  - stay = days × per night; food = travellers × days × per person per day;
    transport = days × per day. Nights equal days, as for curated trips (§8.5).
  - Entry fees stay unknown, one per sight: we have no fee data and never guess.
  - A figure left out leaves its line unavailable, counted as one unknown item.
  - The buffer is 10% of what is known, as §8.5 says, and stays `derived`.
  - A line made from one figure carries that figure's `user_input` source; the Budget
    view labels it "Your estimate" and its legend explains the label.
- **Edits recost from them** (T-202). With no dataset, an edited version's budget is
  worked out again from the trip's current figures. The planner remains the one LLM
  node; none of this calls a model.
- **Telling meals from sights.** A Map-only meal stop now carries a meal-specific
  unavailable source ("Meal prices", `no_cost_data`), so the recost can still count
  sights. Versions saved before this change have no such source; if one of them is
  recosted from figures added later, its meals are counted as unknown sights. That only
  raises the unknown count, and the trip is already out of date.

## Consequences

- A Map-only trip can show a budget, a meter and a remaining amount, all marked as the
  traveller's own. Nothing on it is our data.
- Map-only trips without figures are unchanged: still "cannot estimate".
