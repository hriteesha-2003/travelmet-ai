"""T-214 (TRIP-09): a Map-only trip budgeted from the traveller's own estimates.

The check: the budget shows `user_input` lines. Stay, food and transport come from the
traveller's figures, in the trip's currency; entry fees stay unknown (§8.5, never
guessed); a curated destination is priced from its index and refuses them.
"""

from typing import Any

from app.modules.itinerary.schemas import ItineraryBudget
from app.planning.recost import TripFacts, recost
from tests.unit.planning_fakes import NOW, World, trip_doc
from tests.unit.test_planning_nodes import costed
from tests.unit.test_planning_save import MAP_ONLY, run

THEIRS = {
    "stay_per_night_minor": 300_000,  # INR 3,000 a night for the group
    "food_per_person_day_minor": 80_000,  # INR 800 each a day
    "transport_per_day_minor": 50_000,  # INR 500 a day
}


def map_only(**assumptions: Any) -> World:
    return World(trip=trip_doc(destination={**MAP_ONLY}, cost_assumptions=assumptions or THEIRS))


def lines(budget: ItineraryBudget) -> dict[str, Any]:
    return {line.category: line for line in budget.lines}


# --- The T-214 check -----------------------------------------------------------------------


def test_the_budget_shows_user_input_lines() -> None:
    world = map_only()
    run(world)
    version = world.versions.only()
    budget = version.budget

    assert budget is not None and budget.currency == "INR"
    by = lines(budget)
    days, people = 3, 2
    expected = {
        "stay": 300_000 * days,
        "food": 80_000 * people * days,
        "transport": 50_000 * days,
    }
    for category, minor in expected.items():
        amount = by[category].amount
        assert amount.source.type == "user_input", category
        assert amount.source.name.startswith("Your estimate"), category
        assert amount.value is not None and amount.value.typical_minor == minor, category
    # Entry fees: one unknown per sight, never guessed.
    sights = [a for d in version.days for a in d.slots if a.cost.source.name != "Meal prices"]
    assert by["activities"].amount.value is None
    assert by["activities"].unknown_items == len(sights) > 0
    # The buffer is ours: 10% of what is known, derived from their figures.
    known = sum(expected.values())
    assert by["buffer"].amount.source.type == "derived"
    assert by["buffer"].amount.value is not None
    assert by["buffer"].amount.value.typical_minor == known // 10
    assert budget.typical_minor == known + known // 10
    assert budget.remaining_minor == 4_000_000 - budget.typical_minor  # same currency
    assert budget.unknown_items == len(sights)


def test_a_figure_left_out_leaves_its_line_unknown() -> None:
    world = map_only(stay_per_night_minor=300_000)
    run(world)
    budget = world.versions.only().budget

    assert budget is not None
    by = lines(budget)
    assert by["stay"].amount.source.type == "user_input"
    for category in ("food", "transport"):
        assert by[category].amount.value is None
        assert by[category].amount.source.status == "unavailable"
        assert by[category].unknown_items == 1


def test_without_their_figures_a_map_only_trip_still_cannot_estimate() -> None:
    world = World(trip=trip_doc(destination={**MAP_ONLY}))
    run(world)
    assert world.versions.only().budget is None


def test_the_costs_step_says_it_uses_their_estimates() -> None:
    world = map_only()
    costs = costed(world)["costs"]

    assert costs.currency is None and costs.assumptions is not None
    stay = costs.assumptions.stay_per_night
    assert stay is not None and stay.source.type == "user_input"
    assert stay.value is not None and stay.value.currency == "INR"
    done = world.progress.of("estimate_costs")[-1]
    assert done.message == "No price data for this destination; using your own estimates"


def test_an_edit_works_the_budget_out_again_from_their_figures() -> None:
    """T-202's recost, with no dataset: one day fewer stop keeps the same lines."""
    world = map_only()
    run(world)
    version = world.versions.only()
    first = version.days[0]
    shorter = version.model_copy(
        update={"days": [first.model_copy(update={"slots": first.slots[:1]}), *version.days[1:]]}
    )
    trip = trip_doc(destination={**MAP_ONLY}, cost_assumptions=THEIRS)

    budget = recost(shorter, TripFacts.of(trip), None, NOW)

    assert budget is not None and version.budget is not None
    by = lines(budget)
    assert by["stay"].amount.source.type == "user_input"
    assert by["stay"].amount == lines(version.budget)["stay"].amount
    removed = sum(1 for a in first.slots[1:] if a.cost.source.name != "Meal prices")
    assert budget.unknown_items == version.budget.unknown_items - removed


def test_recost_without_a_dataset_or_figures_has_no_budget() -> None:
    world = World(trip=trip_doc(destination={**MAP_ONLY}))
    run(world)
    version = world.versions.only()
    trip = trip_doc(destination={**MAP_ONLY})
    assert recost(version, TripFacts.of(trip), None, NOW) is None
