"""The deterministic critic and auto-fix (T-124, §10.4, PLAN-06, PLAN-14).

The T-124 check: fixtures for every check in §10.4. Each starts from the fake
Planner's clean draft of the Jaipur fixture (tests/unit/planning_fakes.py) and breaks
one thing. Day 1 of that draft:

    09:30 Hawa Mahal (120 min) · 13:00 Food 0 (75) · 15:00 Amber Fort (150) · 19:30 Food 1

The schema check runs where the Planner's answer is read (test_planning_planner.py,
test_planning_revisions.py): a draft in the state always matches the schema.
"""

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest

from app.core.provenance import Fact, unavailable
from app.modules.itinerary.schemas import CheckName, Severity, Slot
from app.planning.critic import Facts, budget_status, review, why_problem
from app.planning.nodes.clusters import cluster_days
from app.planning.nodes.context import load_context
from app.planning.nodes.costs import estimate_costs
from app.planning.nodes.planner import planner
from app.planning.nodes.research import research_places
from app.planning.nodes.validate import facts_of
from app.planning.nodes.weather import fetch_weather
from app.planning.rules import PACE_RULES
from app.planning.state import Conversion, Critique, Draft, Finding, PlannedStop, PlanState
from app.planning.travel import Hop, Travel
from tests.unit.planning_fakes import World

HAWA, AMBER, ALBERT, PARK = (
    "osm:node/542886858",
    "osm:relation/2591473",
    "osm:node/1496872519",
    "osm:way/1",
)
FOOD0, FOOD1, FOOD2 = "osm:node/5000", "osm:node/5001", "osm:node/5002"


@pytest.fixture(scope="module")
def planned() -> tuple[Draft, Facts]:
    world, state = World(), PlanState()
    nodes = (load_context, research_places, fetch_weather, estimate_costs, cluster_days, planner)
    for node in nodes:
        state.update(asyncio.run(node(state, world.runtime())))
    return state["draft"], facts_of(state)


def stop(place_id: str, start: str, why: str = "Fits your interest in history") -> PlannedStop:
    hour = int(start[:2])
    slot: Slot = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return PlannedStop(slot=slot, place_id=place_id, start=start, why_tag="history", why=why)


def with_day(draft: Draft, number: int, *stops: PlannedStop) -> Draft:
    days = [
        d.model_copy(update={"slots": list(stops)}) if d.day == number else d for d in draft.days
    ]
    return draft.model_copy(update={"days": days})


def findings(
    critique: Critique, check: CheckName, severity: Severity | None = None
) -> list[Finding]:
    return [f for f in critique.findings if f.check == check and severity in (None, f.severity)]


def day_of(draft: Draft, number: int) -> list[tuple[str, str]]:
    return [(s.start, s.place_id) for s in next(d for d in draft.days if d.day == number).slots]


def test_the_fake_planners_draft_is_clean(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    fixed, critique = review(draft, facts)

    assert fixed == draft and critique.fixes == [] and critique.replan == []
    # Only notes: the fixture's places have no opening hours, except Amber Fort's.
    assert {f.severity for f in critique.findings} == {"info"}
    assert all(f.check == "opening_hours" for f in critique.findings)


# --- Invalid place id ---------------------------------------------------------------


def test_an_unknown_id_is_critical_and_its_day_replanned(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    broken = with_day(draft, 2, stop("osm:node/424242", "09:30"), *draft.days[1].slots[1:])
    _, critique = review(broken, facts)

    (found,) = findings(critique, "invalid_place_id")
    assert (found.severity, found.day, found.place_id) == ("critical", 2, "osm:node/424242")
    assert critique.replan == [2]  # no auto-fix: re-plan that day


# --- Internal consistency -----------------------------------------------------------


def test_a_missing_day_is_critical(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    _, critique = review(draft.model_copy(update={"days": draft.days[:2]}), facts)

    (found,) = findings(critique, "consistency")
    assert (found.severity, found.day, found.message) == (
        "critical",
        3,
        "Day 3 is missing from the plan",
    )
    assert critique.replan == [3]


def test_overlapping_times_are_recomputed(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    crowded = with_day(
        draft, 1, *(s.model_copy(update={"start": "09:30"}) for s in draft.days[0].slots)
    )
    fixed, critique = review(crowded, facts)

    assert findings(critique, "consistency") == []
    assert "Recomputed the start times on day 1 so stops don't overlap" in [
        f.message for f in critique.fixes
    ]
    starts = [s for s, _ in day_of(fixed, 1)]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)


def test_a_slot_that_does_not_match_its_time_is_relabelled(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    slots = list(draft.days[0].slots)
    slots[2] = slots[2].model_copy(update={"slot": "morning"})  # Amber Fort at 15:00
    fixed, critique = review(with_day(draft, 1, *slots), facts)

    assert fixed.days[0].slots[2].slot == "afternoon"
    assert findings(critique, "consistency") == []


# --- Duplicate attraction -------------------------------------------------------------


def test_a_second_visit_is_removed(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    again = with_day(draft, 2, stop(HAWA, "09:30"), *draft.days[1].slots[1:])
    fixed, critique = review(again, facts)

    assert findings(critique, "duplicate_attraction") == []
    assert [p for d in fixed.days for _, p in day_of(fixed, d.day)].count(HAWA) == 1
    assert "Removed a second visit to Hawa Mahal on day 2" in [f.message for f in critique.fixes]


# --- Budget ---------------------------------------------------------------------------


def budgeted(facts: Facts, minor: int) -> Facts:
    return replace(facts, context=facts.context.model_copy(update={"budget_minor": minor}))


def test_over_budget_swaps_the_costliest_sight_for_a_cheaper_one(
    planned: tuple[Draft, Facts],
) -> None:
    """Amber Fort (₹1,000 a person) → Albert Hall Museum (₹600): same interest (culture),
    same cluster, the best-scored of the cheaper ones."""
    draft, facts = planned
    status = budget_status(draft, facts)
    assert not isinstance(status, str)
    tight = budgeted(facts, status.typical - 1)
    fixed, critique = review(draft, tight)

    assert findings(critique, "budget") == []
    places = [p for _, p in day_of(fixed, 1)]
    assert AMBER not in places and ALBERT in places
    swapped = next(s for s in fixed.days[0].slots if s.place_id == ALBERT)
    assert swapped.why_from == "template"  # the old line was about the old place
    assert (
        critique.fixes[0].message
        == "Swapped Amber Fort for Albert Hall Museum on day 1 to lower the cost"
    )


def test_over_budget_with_no_swap_left_is_replanned(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    status = budget_status(draft, facts)
    assert not isinstance(status, str)
    tight = budgeted(facts, status.minimum + 1)  # reachable, but not with day 1's fees
    _, critique = review(draft, tight)

    (found,) = findings(critique, "budget")
    assert found.severity == "critical" and found.message.startswith("The typical cost, about INR ")
    assert critique.replan == [1]  # the only day with paid sights or fares


def test_a_budget_below_the_tiers_minimum_states_it_and_is_not_replanned(
    planned: tuple[Draft, Facts],
) -> None:
    """E13: no plan can meet it, so no revision is spent on it."""
    draft, facts = planned
    status = budget_status(draft, facts)
    assert not isinstance(status, str)
    _, critique = review(draft, budgeted(facts, status.minimum - 1))

    (found,) = findings(critique, "budget")
    assert found.severity == "critical"
    assert found.message == (
        "Even with free sights and no fares, this trip costs about INR 23,093 at the "
        f"mid-range stay tier, above the budget of INR {round((status.minimum - 1) / 100):,}"
    )
    assert critique.replan == []


def test_no_prices_or_no_rate_means_the_budget_is_not_checked(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    map_only = replace(facts, costs=facts.costs.model_copy(update={"currency": None}))
    (found,) = findings(review(draft, map_only)[1], "budget")
    assert (found.severity, found.message) == (
        "info",
        "The budget wasn't checked: there are no prices for this destination",
    )

    no_rate = Conversion(
        base="INR",
        quote="USD",
        rate=Fact[Decimal](value=None, source=unavailable("Frankfurter", "fx_unavailable")),
        rate_date=None,
    )
    dollars = replace(
        facts,
        context=facts.context.model_copy(update={"currency": "USD"}),
        costs=facts.costs.model_copy(update={"fx": no_rate}),
    )
    (found,) = findings(review(draft, dollars)[1], "budget")
    assert found.message == "The budget wasn't checked: conversion from INR to USD is unavailable"


# --- Schedule feasibility -------------------------------------------------------------


def test_a_day_too_full_loses_its_lowest_scored_sights(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    full = with_day(
        draft,
        1,
        stop(HAWA, "08:30"),
        stop(AMBER, "10:35"),
        stop(FOOD0, "13:10"),
        stop(ALBERT, "14:30"),
        stop(PARK, "16:35"),
        stop(FOOD1, "19:30"),
    )  # 450 minutes of visits: balanced allows 300 + 60
    fixed, critique = review(full, facts)

    assert findings(critique, "schedule_feasibility") == []
    assert [p for _, p in day_of(fixed, 1)] == [HAWA, AMBER, FOOD0, FOOD1]
    assert [f.message for f in critique.fixes if f.check == "schedule_feasibility"] == [
        "Removed Central Park from day 1: the day was too full",  # 0.3, the later of a tie
        "Removed Albert Hall Museum from day 1: the day was too full",
    ]


def test_stops_outside_the_day_window_are_moved(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    slots = list(draft.days[0].slots)
    slots[0] = slots[0].model_copy(update={"start": "07:00"})
    slots[3] = slots[3].model_copy(update={"start": "21:30"})  # dinner would end 22:45
    fixed, critique = review(with_day(draft, 1, *slots), facts)

    assert findings(critique, "schedule_feasibility") == []
    assert day_of(fixed, 1)[0] == ("08:00", HAWA)
    assert day_of(fixed, 1)[-1] == ("20:45", FOOD1)  # ends at 22:00


# --- Excessive travel -----------------------------------------------------------------


class LineTravel(Travel):
    """Places on a line, `per_unit` minutes apart by taxi; anything else 5 minutes."""

    def __init__(self, at: dict[str, int], per_unit: float) -> None:
        self.at, self.per_unit = at, per_unit
        self._cache = {}

    def _measure(self, a: str, b: str) -> Hop:
        if a == b:
            return Hop(0.0, 0.0, "walk", approximate=False)
        if a in self.at and b in self.at:
            return Hop(3000.0, self.per_unit * abs(self.at[a] - self.at[b]), "taxi", False)
        return Hop(3000.0, 5.0, "taxi", False)


def zigzag(facts: Facts, per_unit: float) -> Facts:
    """Hawa Mahal, Albert Hall and Amber Fort at 0, 1, 2; each a 30-minute visit."""
    places = dict(facts.places)
    for pid in (HAWA, ALBERT, AMBER):
        visit = places[pid].visit_min.model_copy(update={"value": 30})
        places[pid] = places[pid].model_copy(update={"visit_min": visit})
    packed = facts.context.model_copy(update={"pace": "packed", "rules": PACE_RULES["packed"]})
    return replace(
        facts,
        places=places,
        context=packed,
        travel=LineTravel({HAWA: 0, ALBERT: 1, AMBER: 2}, per_unit),
    )


def test_a_zigzag_day_is_reordered_by_nearest_neighbour(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    there_and_back = with_day(
        draft,
        1,
        stop(HAWA, "09:00"),
        stop(AMBER, "10:00"),
        stop(ALBERT, "11:00"),
        stop(FOOD0, "13:00"),
        stop(FOOD1, "19:30"),
    )  # 0 → 2 → 1: 30 units of travel; 0 → 1 → 2 is 20
    fixed, critique = review(there_and_back, zigzag(facts, per_unit=10))

    assert [p for _, p in day_of(fixed, 1)][:3] == [HAWA, ALBERT, AMBER]
    assert "Reordered day 1's stops to cut travel from 40 to 30 minutes" in [
        f.message for f in critique.fixes
    ]
    assert findings(critique, "excessive_travel") == []


def test_travel_over_half_the_day_is_critical(planned: tuple[Draft, Facts]) -> None:
    """Lunch beside Albert Hall, dinner beside Amber Fort: nothing to reorder."""
    draft, facts = planned
    far = with_day(
        draft,
        1,
        stop(HAWA, "09:00"),
        stop(ALBERT, "10:40"),
        stop(FOOD0, "12:30"),
        stop(AMBER, "15:00"),
        stop(FOOD1, "19:30"),
    )
    line = {HAWA: 0, ALBERT: 1, FOOD0: 1, AMBER: 2, FOOD1: 2}
    stretched = replace(zigzag(facts, per_unit=70), travel=LineTravel(line, per_unit=70))
    _, critique = review(far, stretched)

    # 140 minutes of travel to 90 of visits: over 50%, with legs over an hour.
    severities = sorted(f.severity for f in findings(critique, "excessive_travel"))
    assert severities == ["critical", "warning"]
    assert critique.replan == [1]


# --- Opening hours --------------------------------------------------------------------


def with_hours(facts: Facts, place_id: str, hours: str) -> Facts:
    places = dict(facts.places)
    places[place_id] = places[place_id].model_copy(update={"tags": {"opening_hours": hours}})
    return replace(facts, places=places)


def test_a_visit_outside_its_hours_is_moved_inside(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    fixed, critique = review(draft, with_hours(facts, AMBER, "Mo-Su 16:00-20:00"))

    assert findings(critique, "opening_hours", "critical") == []
    assert ("16:00", AMBER) in day_of(fixed, 1)
    assert "Moved Amber Fort on day 1 to 16:00, inside its opening hours" in [
        f.message for f in critique.fixes
    ]


def test_a_place_closed_that_day_is_critical(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned  # day 1 is Thursday 14 January 2027
    _, critique = review(draft, with_hours(facts, AMBER, "Th off; Fr-We 09:00-18:00"))

    (found,) = findings(critique, "opening_hours", "critical")
    assert (found.day, found.place_id, found.message) == (
        1,
        AMBER,
        "Amber Fort is closed on Thursdays",
    )
    assert critique.replan == [1]


def test_hours_that_cannot_be_read_are_noted_not_guessed(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    _, critique = review(draft, with_hours(facts, AMBER, "sunrise-sunset"))

    assert findings(critique, "opening_hours", "critical") == []
    notes = [f.message for f in findings(critique, "opening_hours", "info") if f.day == 1]
    assert notes == ["Opening hours not verified on day 1: Hawa Mahal, Food 0, Amber Fort, Food 1"]


# --- Meal periods ---------------------------------------------------------------------


def test_a_missing_lunch_is_added_from_nearby(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    no_lunch = with_day(draft, 1, *[s for s in draft.days[0].slots if s.place_id != FOOD0])
    fixed, critique = review(no_lunch, facts)

    assert findings(critique, "meal_period") == []
    (added,) = [f for f in critique.fixes if f.check == "meal_period"]
    assert added.message == "Added lunch at Food 0 on day 1"  # nearest, and now unused
    lunch = next(s for s in fixed.days[0].slots if s.place_id == FOOD0)
    assert (lunch.start, lunch.slot, lunch.why_from) == ("13:00", "afternoon", "template")


# --- Why lines ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("why", "problem"),
    [
        ("Built in 1799 for the royal women", "digits"),
        ("Entry costs just ₹ a little", "currency"),
        ("Costs only a few rupees", "currency"),
        ("See www.example.com for details", "link"),
        ("The best view of the old city", "superlative"),
        ("Jaipur's most famous palace", "superlative"),
        ("A must-see for history lovers", "superlative"),
        ("A palace that fits your interest in history", None),
        ("Topography lovers enjoy the hills", None),  # "top" only as a word
    ],
)
def test_why_line_rules(why: str, problem: str | None) -> None:
    assert why_problem(why, "history", ["history", "food"]) == problem


def test_a_tag_outside_the_trips_interests_breaks_the_rules() -> None:
    assert why_problem("A lively night out", "nightlife", ["history", "food"]) == "tag"


def test_a_bad_why_line_is_replaced_with_a_template(planned: tuple[Draft, Facts]) -> None:
    draft, facts = planned
    slots = list(draft.days[0].slots)
    slots[0] = slots[0].model_copy(update={"why": "The most famous palace, built in 1799"})
    fixed, critique = review(with_day(draft, 1, *slots), facts)

    assert findings(critique, "why_line") == []
    first = fixed.days[0].slots[0]
    assert (first.why, first.why_tag, first.why_from) == (
        "Fits your interest in history",
        "history",
        "template",
    )
