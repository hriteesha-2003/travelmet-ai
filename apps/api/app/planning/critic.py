"""The deterministic critic (§10.4, PLAN-06) and its auto-fixes (PLAN-14), T-124.

`review(draft, facts)` fixes what it can, then runs every check again:

1. Auto-fix, in this order, each on the days its check flags:
   duplicates (remove the later visit) → why lines (template) → budget (swap the
   costliest sight for a cheaper one of the same interest from the same cluster) →
   start times (sort, then push each stop past the one before plus travel) → travel
   (reorder sights by nearest neighbour between meals) → meals (add the nearest
   unused place to eat) → opening hours (move a stop inside its hours) → schedule
   (move a stop into 08:00–22:00, else drop the lowest-scored sight).
   A reorder or a move is kept only when it helps.
2. Check everything again. Critical findings block `proposed` (§10.4); the days they
   are on go back to the Planner (§10.5), except a budget no plan can meet: then the
   message states the minimum cost for the stay tier and no revision is asked for.

Pure: no I/O, no clock, no randomness. Legs come from the clusters' road tables.
Measures: a day's visit time counts its sights (meals are not activities, as in the
pace rules); its travel counts every leg, meals included; active time is the two.
"""

import math
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

from app.modules.itinerary.schemas import CheckName, Severity, Slot
from app.modules.trips.options import Interest
from app.planning.budget import Estimate, convert, entry_fee, estimate, format_money, total_in
from app.planning.hours import DAY_NAMES, parse_hours
from app.planning.rules import (
    AFTERNOON_FROM,
    CURRENCY_WORDS,
    DINNER_AT,
    DINNER_WINDOW,
    EARLIEST,
    EVENING_FROM,
    FEASIBLE_SLACK_MIN,
    LATEST,
    LONG_LEG_MIN,
    LUNCH_AT,
    LUNCH_WINDOW,
    SUPERLATIVES,
    TIME_STEP_MIN,
    TRAVEL_SHARE_CRITICAL_PCT,
    TRAVEL_SHARE_WARN_PCT,
)
from app.planning.state import (
    Candidate,
    CostEstimates,
    Critique,
    Draft,
    Finding,
    Fix,
    PlanContext,
    PlannedDay,
    PlannedStop,
)
from app.planning.travel import Travel

LAST_START = 23 * 60 + 55  # the latest start a clock time can hold
MEAL_WHY = "A place to eat close to the day's other stops"
NEARBY_WHY = "A stop close to the day's other places"


@dataclass(frozen=True)
class Facts:
    """What the checks read, built once per review from the graph state."""

    context: PlanContext
    places: Mapping[str, Candidate]  # every candidate, by id
    offered: frozenset[str]  # what the Planner was offered (PLAN-04)
    sights_by_day: Mapping[int, list[str]]  # each cluster's offered sights, best first
    food_by_day: Mapping[int, list[str]]  # each cluster's places to eat, nearest first
    costs: CostEstimates
    travel: Travel

    def date(self, day: int) -> date:
        return self.context.dates[day - 1]

    def duration(self, place_id: str) -> int:
        place = self.places.get(place_id)
        return (place.visit_min.value or 0) if place else 0

    def name(self, place_id: str) -> str:
        place = self.places.get(place_id)
        return place.name if place else "A stop"

    def is_sight(self, place_id: str) -> bool:
        place = self.places.get(place_id)
        return place is not None and place.category == "attraction"

    def is_food(self, place_id: str) -> bool:
        place = self.places.get(place_id)
        return place is not None and place.category == "food"


# --- Review -------------------------------------------------------------------------


def review(draft: Draft, facts: Facts) -> tuple[Draft, Critique]:
    fixes: list[Fix] = []
    for fixer in FIXERS:
        draft, made = fixer(draft, facts)
        fixes += made
    return draft, _critique(draft, facts, fixes)


def review_with_pins(
    draft: Draft, facts: Facts, pins: Mapping[int, list[PlannedStop]]
) -> tuple[Draft, Critique]:
    """`review`, then each day's pinned stops put back where the traveller left them,
    with the day's other stops moved around them (T-205, PLAN-09). The auto-fixes don't
    know about pins, so this runs after them, and the checks run again on the result."""
    draft, critique = review(draft, facts)
    if not pins:
        return draft, critique
    days = [around_pins(d, pins[d.day], facts) if pins.get(d.day) else d for d in draft.days]
    draft = draft.model_copy(update={"days": days})
    return draft, _critique(draft, facts, critique.fixes)


def around_pins(day: PlannedDay, pins: list[PlannedStop], facts: Facts) -> PlannedDay:
    """The pins at their own times. Every other stop keeps its order and starts no
    earlier than it did, after the stop before it (visit plus travel). A stop that
    can't end before the next pin goes after it."""
    pinned = {p.place_id for p in pins}
    free = sorted((s for s in day.slots if s.place_id not in pinned), key=lambda s: _min(s.start))
    fixed = sorted(pins, key=lambda s: _min(s.start))
    out: list[PlannedStop] = []
    while free or fixed:
        pin = fixed[0] if fixed else None
        if free and (pin is None or _min(free[0].start) < _min(pin.start)):
            stop = free[0]
            start = _min(stop.start)
            if out:
                prev = out[-1]
                ready = _end(prev, facts) + math.ceil(
                    facts.travel.hop(prev.place_id, stop.place_id).minutes
                )
                start = max(start, _step_up(ready))
            if pin is not None:
                to_pin = math.ceil(facts.travel.hop(stop.place_id, pin.place_id).minutes)
                if start + facts.duration(stop.place_id) + to_pin > _min(pin.start):
                    out.append(fixed.pop(0))  # no room before the pin: the pin comes first
                    continue
            start = min(start, LAST_START)
            out.append(stop.model_copy(update={"start": _clock(start), "slot": slot_of(start)}))
            free.pop(0)
        else:
            out.append(fixed.pop(0))
    return day.model_copy(update={"slots": out})


def _critique(draft: Draft, facts: Facts, fixes: list[Fix]) -> Critique:
    findings = check(draft, facts)
    replan = {f.day for f in findings if f.severity == "critical" and f.day is not None}
    replan |= _budget_days(draft, facts, findings)
    return Critique(findings=findings, fixes=fixes, replan=sorted(replan))


def check(draft: Draft, facts: Facts) -> list[Finding]:
    """Every §10.4 check, in the table's order. (The schema check runs when the
    Planner's answer is read: a draft in the state always matches the schema.)"""
    return [
        *_invalid_ids(draft, facts),
        *_consistency(draft, facts),
        *_duplicates(draft, facts),
        *_budget(draft, facts),
        *_feasibility(draft, facts),
        *_travel(draft, facts),
        *_hours(draft, facts),
        *_meals(draft, facts),
        *_why(draft, facts),
    ]


def _finding(
    check: CheckName, severity: Severity, day: int | None, message: str, place: str | None = None
) -> Finding:
    return Finding(check=check, severity=severity, day=day, place_id=place, message=message[:300])


# --- Checks -------------------------------------------------------------------------


def _invalid_ids(draft: Draft, facts: Facts) -> list[Finding]:
    return [
        _finding(
            "invalid_place_id",
            "critical",
            d.day,
            f"Day {d.day} has a stop that isn't one of the places found for this trip",
            s.place_id,
        )
        for d in draft.days
        for s in d.slots
        if s.place_id not in facts.offered
    ]


def _consistency(draft: Draft, facts: Facts) -> list[Finding]:
    present = {d.day for d in draft.days}
    found = [
        _finding("consistency", "critical", n, f"Day {n} is missing from the plan")
        for n in range(1, len(facts.context.dates) + 1)
        if n not in present
    ]
    found += [
        _finding(
            "consistency",
            "critical",
            d.day,
            f"Day {d.day}: stop times overlap or don't match their slots",
        )
        for d in draft.days
        if _times_wrong(d, facts)
    ]
    return found


def _times_wrong(day: PlannedDay, facts: Facts) -> bool:
    for prev, stop in pairwise(day.slots):
        ready = _end(prev, facts) + math.ceil(
            facts.travel.hop(prev.place_id, stop.place_id).minutes
        )
        if _min(stop.start) < ready:
            return True
    return any(s.slot != slot_of(_min(s.start)) for s in day.slots)


def _duplicates(draft: Draft, facts: Facts) -> list[Finding]:
    seen: set[str] = set()
    found = []
    for d in draft.days:
        for s in d.slots:
            if not facts.is_sight(s.place_id):
                continue
            if s.place_id in seen:
                name = facts.name(s.place_id)
                message = f"{name} is planned twice; the visit on day {d.day} repeats it"
                found.append(
                    _finding("duplicate_attraction", "critical", d.day, message, s.place_id)
                )
            seen.add(s.place_id)
    return found


@dataclass(frozen=True)
class BudgetStatus:
    estimate: Estimate
    typical: int  # in the trip's currency
    minimum: int
    budget: int

    @property
    def over(self) -> bool:
        return self.typical > self.budget

    @property
    def reachable(self) -> bool:
        """Some plan could meet the budget: stay and food alone fit."""
        return self.minimum <= self.budget


def budget_status(draft: Draft, facts: Facts) -> BudgetStatus | str:
    """The budget compared, or why it can't be (a message for an info finding)."""
    context, costs = facts.context, facts.costs
    found = estimate(draft, context, costs, facts.places, facts.travel)
    if found is None:
        return "The budget wasn't checked: there are no prices for this destination"
    rate = _rate(costs, context)
    if rate is None:
        return (
            f"The budget wasn't checked: conversion from {found.currency} to "
            f"{context.currency} is unavailable"
        )
    return BudgetStatus(
        estimate=found,
        typical=total_in(found, context.currency, rate).typical,  # as the saved budget
        minimum=convert(found.minimum.typical, found.currency, context.currency, rate),
        budget=context.budget_minor,
    )


def _rate(costs: CostEstimates, context: PlanContext) -> Decimal | None:
    if costs.currency == context.currency or costs.fx is None:
        return Decimal(1) if costs.currency == context.currency else None
    return costs.fx.rate.value


def _budget(draft: Draft, facts: Facts) -> list[Finding]:
    status = budget_status(draft, facts)
    if isinstance(status, str):
        return [_finding("budget", "info", None, status)]
    if not status.over:
        return []
    currency, tier = facts.context.currency, facts.context.stay_tier.replace("_", "-")
    budget = format_money(status.budget, currency)
    if not status.reachable:
        message = (
            f"Even with free sights and no fares, this trip costs about "
            f"{format_money(status.minimum, currency)} at the {tier} stay tier, above the "
            f"budget of {budget}"
        )
    else:
        message = (
            f"The typical cost, about {format_money(status.typical, currency)}, is over the "
            f"budget of {budget}"
        )
    return [_finding("budget", "critical", None, message)]


def _budget_days(draft: Draft, facts: Facts, findings: list[Finding]) -> set[int]:
    """Days a revision could make cheaper: those with a paid sight or a fare."""
    if not any(f.check == "budget" and f.severity == "critical" for f in findings):
        return set()
    status = budget_status(draft, facts)
    if isinstance(status, str) or not status.reachable:
        return set()  # no plan meets it: say so, don't spend revisions
    days = set()
    for d in draft.days:
        paid = any((fee_of(facts, s.place_id) or 0) > 0 for s in d.slots)
        fares = any(h.mode != "walk" for h in facts.travel.hops(_route(d)))
        if paid or fares:
            days.add(d.day)
    return days


def _feasibility(draft: Draft, facts: Facts) -> list[Finding]:
    rules = facts.context.rules
    limit = rules.max_activity_min + FEASIBLE_SLACK_MIN
    found = []
    for d in draft.days:
        visit, travel = _visit(d, facts), _travel_min(d, facts)
        if visit + travel > limit:
            message = (
                f"Day {d.day} has {visit + travel} minutes of visits and travel; the "
                f"{facts.context.pace} pace allows {rules.max_activity_min}"
            )
            found.append(_finding("schedule_feasibility", "critical", d.day, message))
        for s in d.slots:
            if _min(s.start) < _min(EARLIEST) or _end(s, facts) > _min(LATEST):
                message = (
                    f"{facts.name(s.place_id)} on day {d.day} falls outside {EARLIEST}–{LATEST}"
                )
                found.append(
                    _finding("schedule_feasibility", "critical", d.day, message, s.place_id)
                )
    return found


def _travel(draft: Draft, facts: Facts) -> list[Finding]:
    found = []
    for d in draft.days:
        visit, travel = _visit(d, facts), _travel_min(d, facts)
        if visit + travel and 100 * travel > TRAVEL_SHARE_WARN_PCT * (visit + travel):
            critical = 100 * travel > TRAVEL_SHARE_CRITICAL_PCT * (visit + travel)
            share = round(100 * travel / (visit + travel))
            message = f"Travel takes {share}% of day {d.day}'s active time"
            found.append(
                _finding("excessive_travel", "critical" if critical else "warning", d.day, message)
            )
        if any(h.minutes > LONG_LEG_MIN for h in facts.travel.hops(_route(d))):
            message = f"A leg on day {d.day} takes over {LONG_LEG_MIN} minutes"
            found.append(_finding("excessive_travel", "warning", d.day, message))
    return found


def _hours(draft: Draft, facts: Facts) -> list[Finding]:
    found = []
    for d in draft.days:
        weekday = facts.date(d.day).weekday()
        unverified = []
        for s in d.slots:
            place = facts.places.get(s.place_id)
            if place is None:
                continue
            hours = parse_hours(place.tags.get("opening_hours"))
            if hours is None:
                unverified.append(place.name)
            elif not hours.on(weekday):
                message = f"{place.name} is closed on {DAY_NAMES[weekday]}s"
                found.append(_finding("opening_hours", "critical", d.day, message, s.place_id))
            elif not hours.fits(weekday, _min(s.start), _end(s, facts)):
                message = (
                    f"{place.name} is open {_spans(hours.on(weekday))} on "
                    f"{DAY_NAMES[weekday]}s; the visit at {s.start} doesn't fit"
                )
                found.append(_finding("opening_hours", "critical", d.day, message, s.place_id))
        if unverified:
            message = f"Opening hours not verified on day {d.day}: {', '.join(unverified)}"
            found.append(_finding("opening_hours", "info", d.day, message))
    return found


def _meals(draft: Draft, facts: Facts) -> list[Finding]:
    found = []
    for d in draft.days:
        for meal, window in (("lunch", LUNCH_WINDOW), ("dinner", DINNER_WINDOW)):
            if not _has_meal(d, facts, window):
                found.append(
                    _finding("meal_period", "warning", d.day, f"Day {d.day} has no {meal} stop")
                )
    return found


def _why(draft: Draft, facts: Facts) -> list[Finding]:
    interests = facts.context.interests
    return [
        _finding(
            "why_line",
            "warning",
            d.day,
            f"The reason given for {facts.name(s.place_id)} breaks the rules for why lines",
            s.place_id,
        )
        for d in draft.days
        for s in d.slots
        if s.why_from == "model" and why_problem(s.why, s.why_tag, interests)
    ]


def why_problem(text: str, tag: Interest, interests: list[Interest]) -> str | None:
    """Why a why line breaks §10.4's rules, or None when it's fine."""
    lowered = text.casefold()
    if tag not in interests:
        return "tag"
    if any(c.isdigit() for c in text):
        return "digits"
    if any(unicodedata.category(c) == "Sc" for c in text) or _words(lowered, CURRENCY_WORDS):
        return "currency"
    if re.search(r"https?:|www\.|\b[\w-]+\.(?:com|org|net|in|sg|io)\b", lowered):
        return "link"
    if _words(lowered, SUPERLATIVES):
        return "superlative"
    return None


def _words(text: str, phrases: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![\w-]){re.escape(p)}(?![\w-])", text) for p in phrases)


# --- Auto-fixes (PLAN-14) -------------------------------------------------------------

Fixer = Callable[[Draft, Facts], tuple[Draft, list[Fix]]]


def _fix_duplicates(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    seen: set[str] = set()
    fixes, days = [], []
    for d in draft.days:
        kept = []
        for s in d.slots:
            if facts.is_sight(s.place_id) and s.place_id in seen:
                message = f"Removed a second visit to {facts.name(s.place_id)} on day {d.day}"
                fixes.append(Fix(check="duplicate_attraction", day=d.day, message=message))
                continue
            seen.add(s.place_id)
            kept.append(s)
        days.append(
            d if len(kept) == len(d.slots) else retime(d.model_copy(update={"slots": kept}), facts)
        )
    return draft.model_copy(update={"days": days}), fixes


def _fix_why(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    interests = facts.context.interests
    fixes, days = [], []
    for d in draft.days:
        slots = []
        for s in d.slots:
            if s.why_from == "model" and why_problem(s.why, s.why_tag, interests):
                s = template_why(s, facts)
                message = (
                    f"Replaced the reason given for {facts.name(s.place_id)} with a standard line"
                )
                fixes.append(Fix(check="why_line", day=d.day, message=message))
            slots.append(s)
        days.append(d.model_copy(update={"slots": slots}))
    return draft.model_copy(update={"days": days}), fixes


def template_why(stop: PlannedStop, facts: Facts) -> PlannedStop:
    """§10.4's template line ("Fits your interest in history"), from the place's data."""
    interests = facts.context.interests
    place = facts.places.get(stop.place_id)
    if facts.is_food(stop.place_id):
        tag: Interest = "food" if "food" in interests else interests[0]
        text = f"Fits your interest in {tag}" if tag == "food" else MEAL_WHY
    else:
        served = [t for t in (place.interest_tags if place else []) if t in interests]
        tag = stop.why_tag if stop.why_tag in served else (served[0] if served else interests[0])
        text = f"Fits your interest in {tag}" if served else NEARBY_WHY
    return stop.model_copy(update={"why_tag": tag, "why": text, "why_from": "template"})


def _fix_budget(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    fixes: list[Fix] = []

    def fee(place_id: str) -> int | None:
        return fee_of(facts, place_id)

    cluster_of = {pid: day for day, ids in facts.sights_by_day.items() for pid in ids}
    for _ in range(sum(len(d.slots) for d in draft.days)):
        status = budget_status(draft, facts)
        if isinstance(status, str) or not status.over or not status.reachable:
            break
        used = {s.place_id for d in draft.days for s in d.slots}
        paid = sorted(
            (
                (-(fee(s.place_id) or 0), d.day, n, s)
                for d in draft.days
                for n, s in enumerate(d.slots)
                if (fee(s.place_id) or 0) > 0
            ),
            key=lambda item: item[:3],
        )
        swap = None
        for minus_fee, day, n, stop in paid:
            original = facts.places[stop.place_id]
            pool = facts.sights_by_day.get(cluster_of.get(stop.place_id, day), [])
            cheaper = [
                facts.places[p]
                for p in pool
                if p not in used
                and p in facts.places
                and (fee(p) is not None and (fee(p) or 0) < -minus_fee)
                and set(facts.places[p].interest_tags) & set(original.interest_tags)
            ]
            if cheaper:
                swap = (day, n, stop, max(cheaper, key=lambda c: (c.score, -pool.index(c.id))))
                break
        if swap is None:
            break
        day_no, n, stop, choice = swap
        replaced = template_why(stop.model_copy(update={"place_id": choice.id}), facts)
        draft = _replace_stop(draft, day_no, n, replaced, facts)
        old = facts.name(stop.place_id)
        message = f"Swapped {old} for {choice.name} on day {day_no} to lower the cost"
        fixes.append(Fix(check="budget", day=day_no, message=message))
    return draft, fixes


def _fix_times(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    fixes, days = [], []
    for d in draft.days:
        if _times_wrong(d, facts):
            fixed = retime(d, facts)
            if fixed != d:
                message = f"Recomputed the start times on day {d.day} so stops don't overlap"
                fixes.append(Fix(check="consistency", day=d.day, message=message))
            d = fixed
        days.append(d)
    return draft.model_copy(update={"days": days}), fixes


def _fix_travel(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    flagged = {f.day for f in _travel(draft, facts)}
    fixes, days = [], []
    for d in draft.days:
        if d.day in flagged:
            before = _travel_min(d, facts)
            trial = retime(_nearest_neighbour(d, facts), facts)
            after = _travel_min(trial, facts)
            if after < before:
                message = (
                    f"Reordered day {d.day}'s stops to cut travel from {before} to {after} minutes"
                )
                fixes.append(Fix(check="excessive_travel", day=d.day, message=message))
                d = trial
        days.append(d)
    return draft.model_copy(update={"days": days}), fixes


def _nearest_neighbour(day: PlannedDay, facts: Facts) -> PlannedDay:
    """Sights between two meals, reordered from the stop before them; meals stay."""
    stops, times = list(day.slots), [s.start for s in day.slots]
    order: list[PlannedStop] = []
    n = 0
    while n < len(stops):
        if facts.is_food(stops[n].place_id):
            order.append(stops[n])
            n += 1
            continue
        end = n
        while end < len(stops) and not facts.is_food(stops[end].place_id):
            end += 1
        remaining = stops[n:end]
        if not order:
            order.append(remaining.pop(0))
        while remaining:
            here = order[-1].place_id
            nearest = min(
                remaining,
                key=lambda s: (facts.travel.hop(here, s.place_id).minutes, remaining.index(s)),
            )
            remaining.remove(nearest)
            order.append(nearest)
        n = end
    slots = [s.model_copy(update={"start": t}) for s, t in zip(order, times, strict=True)]
    return day.model_copy(update={"slots": slots})


def _fix_meals(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    fixes: list[Fix] = []
    for meal, window, at in (
        ("lunch", LUNCH_WINDOW, LUNCH_AT),
        ("dinner", DINNER_WINDOW, DINNER_AT),
    ):
        for index, d in enumerate(draft.days):
            if _has_meal(d, facts, window):
                continue
            used = {s.place_id for day in draft.days for s in day.slots}
            options = [p for p in facts.food_by_day.get(d.day, []) if p not in used]
            options = options or [
                p for ids in facts.food_by_day.values() for p in ids if p not in used
            ]
            if not options:
                continue
            before = [s for s in d.slots if _min(s.start) <= _min(at)]
            here = (before[-1] if before else d.slots[0]).place_id if d.slots else None
            choice = min(
                options,
                key=lambda p: (
                    facts.travel.hop(here, p).minutes if here else 0.0,
                    options.index(p),
                ),
            )
            stop = template_why(
                PlannedStop(
                    slot=slot_of(_min(at)),
                    place_id=choice,
                    start=at,
                    why_tag=facts.context.interests[0],
                    why=MEAL_WHY,
                ),
                facts,
            )
            fixed = retime(d.model_copy(update={"slots": [*d.slots, stop]}), facts)
            draft = draft.model_copy(
                update={"days": [*draft.days[:index], fixed, *draft.days[index + 1 :]]}
            )
            fixes.append(
                Fix(
                    check="meal_period",
                    day=d.day,
                    message=f"Added {meal} at {facts.name(choice)} on day {d.day}",
                )
            )
    return draft, fixes


def _fix_hours(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    fixes = []
    for finding in [f for f in _hours(draft, facts) if f.severity == "critical"]:
        day_no, place_id = finding.day, finding.place_id
        index = next((n for n, d in enumerate(draft.days) if d.day == day_no), None)
        if index is None or place_id is None:
            continue
        day = draft.days[index]
        hours = parse_hours(facts.places[place_id].tags.get("opening_hours"))
        stop_at = next((n for n, s in enumerate(day.slots) if s.place_id == place_id), None)
        if hours is None or stop_at is None:
            continue
        weekday, stop = facts.date(day.day).weekday(), day.slots[stop_at]
        start, length = _min(stop.start), facts.duration(place_id)
        options = []
        for a, b in hours.on(weekday):
            new = _step_up(max(start, a))
            if new + length > b:
                new = _step_down(b - length)
            if new >= a and new + length <= b:
                options.append(new)
        if not options:
            continue  # closed, or no window long enough: a revision must choose again
        new = min(options, key=lambda t: (abs(t - start), t))
        moved = stop.model_copy(update={"start": _clock(new), "slot": slot_of(new)})
        trial = retime(
            day.model_copy(
                update={"slots": [*day.slots[:stop_at], moved, *day.slots[stop_at + 1 :]]}
            ),
            facts,
        )
        placed = next(s for s in trial.slots if s.place_id == place_id)
        if hours.fits(weekday, _min(placed.start), _end(placed, facts)):
            draft = draft.model_copy(
                update={"days": [*draft.days[:index], trial, *draft.days[index + 1 :]]}
            )
            name = facts.name(place_id)
            message = f"Moved {name} on day {day.day} to {placed.start}, inside its opening hours"
            fixes.append(Fix(check="opening_hours", day=day.day, message=message))
    return draft, fixes


def _fix_feasibility(draft: Draft, facts: Facts) -> tuple[Draft, list[Fix]]:
    fixes = []
    for index in range(len(draft.days)):
        for _ in range(len(draft.days[index].slots) + 2):
            day = draft.days[index]
            if not [f for f in _feasibility(_only(draft, day), facts) if f.day == day.day]:
                break
            changed, message = _ease(day, facts)
            if changed is None:
                break
            draft = draft.model_copy(
                update={"days": [*draft.days[:index], changed, *draft.days[index + 1 :]]}
            )
            fixes.append(Fix(check="schedule_feasibility", day=day.day, message=message))
    return draft, fixes


def _ease(day: PlannedDay, facts: Facts) -> tuple[PlannedDay | None, str]:
    """One change towards a feasible day: an early stop to 08:00, a late one earlier,
    else drop the lowest-scored sight (the later one on a tie)."""
    slots = list(day.slots)
    if slots and _min(slots[0].start) < _min(EARLIEST):
        moved = slots[0].model_copy(update={"start": EARLIEST, "slot": slot_of(_min(EARLIEST))})
        name = facts.name(moved.place_id)
        return retime(
            day.model_copy(update={"slots": [moved, *slots[1:]]}), facts
        ), f"Moved {name} on day {day.day} to {EARLIEST}"
    for n, s in enumerate(slots):
        if _end(s, facts) <= _min(LATEST):
            continue
        latest = _step_down(_min(LATEST) - facts.duration(s.place_id))
        ready = 0
        if n:
            prev = slots[n - 1]
            ready = _end(prev, facts) + math.ceil(
                facts.travel.hop(prev.place_id, s.place_id).minutes
            )
        if ready <= latest < _min(s.start):
            moved = s.model_copy(update={"start": _clock(latest), "slot": slot_of(latest)})
            changed = day.model_copy(update={"slots": [*slots[:n], moved, *slots[n + 1 :]]})
            return changed, f"Moved {facts.name(s.place_id)} on day {day.day} to {moved.start}"
        break
    sights = [
        (facts.places[s.place_id].score, -n, n)
        for n, s in enumerate(slots)
        if facts.is_sight(s.place_id)
    ]
    if len(sights) <= 1:
        return None, ""  # keep the day's last sight: a revision must re-plan it
    _, _, drop = min(sights)
    name = facts.name(slots[drop].place_id)
    changed = retime(day.model_copy(update={"slots": [*slots[:drop], *slots[drop + 1 :]]}), facts)
    return changed, f"Removed {name} from day {day.day}: the day was too full"


FIXERS: tuple[Fixer, ...] = (
    _fix_duplicates,
    _fix_why,
    _fix_budget,
    _fix_times,
    _fix_travel,
    _fix_meals,
    _fix_hours,
    _fix_feasibility,
)


# --- Times ----------------------------------------------------------------------------


def retime(day: PlannedDay, facts: Facts) -> PlannedDay:
    """Stops in start order, each pushed past the one before (its visit plus travel),
    rounded up to 5 minutes; slot names follow the new times. Never earlier."""
    slots: list[PlannedStop] = []
    for stop in sorted(day.slots, key=lambda s: _min(s.start)):
        start = _min(stop.start)
        if slots:
            prev = slots[-1]
            ready = _end(prev, facts) + math.ceil(
                facts.travel.hop(prev.place_id, stop.place_id).minutes
            )
            start = max(start, _step_up(ready))
        start = min(start, LAST_START)
        slots.append(stop.model_copy(update={"start": _clock(start), "slot": slot_of(start)}))
    return day.model_copy(update={"slots": slots})


def slot_of(minute: int) -> Slot:
    if minute >= _min(EVENING_FROM):
        return "evening"
    return "afternoon" if minute >= _min(AFTERNOON_FROM) else "morning"


def _visit(day: PlannedDay, facts: Facts) -> int:
    return sum(facts.duration(s.place_id) for s in day.slots if facts.is_sight(s.place_id))


def _travel_min(day: PlannedDay, facts: Facts) -> int:
    return math.ceil(facts.travel.minutes(_route(day)))


def _route(day: PlannedDay) -> list[str]:
    return [s.place_id for s in day.slots]


def _has_meal(day: PlannedDay, facts: Facts, window: tuple[str, str]) -> bool:
    first, last = _min(window[0]), _min(window[1])
    return any(facts.is_food(s.place_id) and first <= _min(s.start) <= last for s in day.slots)


def _end(stop: PlannedStop, facts: Facts) -> int:
    return _min(stop.start) + facts.duration(stop.place_id)


def _min(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def _clock(minute: int) -> str:
    minute = max(0, min(minute, LAST_START))
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _step_up(minute: int) -> int:
    return -(-minute // TIME_STEP_MIN) * TIME_STEP_MIN


def _step_down(minute: int) -> int:
    return minute // TIME_STEP_MIN * TIME_STEP_MIN


def _spans(intervals: tuple[tuple[int, int], ...]) -> str:
    return ", ".join(f"{_clock(a)}–{'24:00' if b == 1440 else _clock(b)}" for a, b in intervals)


def _only(draft: Draft, day: PlannedDay) -> Draft:
    return draft.model_copy(update={"days": [day]})


def _replace_stop(draft: Draft, day_no: int, n: int, stop: PlannedStop, facts: Facts) -> Draft:
    days = []
    for d in draft.days:
        if d.day == day_no:
            d = retime(
                d.model_copy(update={"slots": [*d.slots[:n], stop, *d.slots[n + 1 :]]}), facts
            )
        days.append(d)
    return draft.model_copy(update={"days": days})


def fee_of(facts: Facts, place_id: str) -> int | None:
    """A sight's typical fee per person, in the destination's currency; None: unknown."""
    found = entry_fee(next((f for f in facts.costs.fees if f.place_id == place_id), None))
    return found.typical if found else None
