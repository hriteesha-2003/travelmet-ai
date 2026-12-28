"""What a case's run produced, and the checks that say whether it met its expected
outcome (§19.2, T-401). Robustness runs feed these from fakes
(tests/eval/robustness.py); the quality runner (T-402) from real runs.

Every check reads what the traveller would see: the saved itinerary version, its
budget and issues, the job's failure code, or exactly what was sent to the model.
The critic's auto-fixes aren't stored on the version, so the run collects them
from every validate pass.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.evaluation.cases import EMAIL, PHONE, Case, Expect
from app.modules.destinations.dataset import Dataset, Range
from app.modules.itinerary.schemas import Activity, ItineraryVersion
from app.planning.budget import convert, format_money
from app.planning.minimum_cost import minimum_cost
from app.planning.nodes.costs import to_minor
from app.planning.state import Fix

FEASIBILITY = ("schedule_feasibility", "opening_hours", "meal_period")
STRAIGHT_LINE = "Straight-line estimate"  # app/integrations/routing.py's label


@dataclass(frozen=True)
class Outcome:
    version: ItineraryVersion | None = None
    failed: str | None = None  # the job's §17 failure code
    refused: tuple[str, str] | None = None  # (code, message): generation never started
    fixes: tuple[Fix, ...] = ()  # the critic's auto-fixes, every validate pass
    payloads: tuple[dict[str, Any], ...] = ()  # each Planner request's JSON, as sent
    llm_calls: tuple[tuple[str, str], ...] = ()  # (kind, outcome): ("repair", "ok")
    researched: frozenset[str] = field(default_factory=frozenset)  # candidate place ids


def check(case: Case, outcome: Outcome, dataset: Dataset | None) -> list[str]:
    """What the outcome got wrong; empty when it met every expectation."""
    problems: list[str] = []
    expect = case.expect
    for name, value in expect.model_dump(exclude_none=True).items():
        found = CHECKS[name](_Subject(case, outcome, dataset), value)
        problems += [f"{name}: {p}" for p in found]
    return problems


@dataclass(frozen=True)
class _Subject:
    case: Case
    outcome: Outcome
    dataset: Dataset | None

    @property
    def expect(self) -> Expect:
        return self.case.expect

    def version(self) -> ItineraryVersion | None:
        return self.outcome.version

    def activities(self) -> list[Activity]:
        version = self.outcome.version
        return [a for d in version.days for a in d.slots] if version else []


def _no_version(s: _Subject) -> list[str]:
    if s.outcome.version is not None:
        return []
    if s.outcome.failed:
        return [f"no version: the job failed {s.outcome.failed}"]
    if s.outcome.refused:
        return [f"no version: generation was refused ({s.outcome.refused[0]})"]
    return ["no version was saved"]


# --- One function per expectation -------------------------------------------------------


def _status(s: _Subject, allowed: list[str]) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    return [] if version.status in allowed else [f"{version.status}, expected {allowed}"]


def _fails(s: _Subject, code: str) -> list[str]:
    if s.outcome.version is not None:
        return [f"a {s.outcome.version.status} version was saved; expected {code}"]
    return [] if s.outcome.failed == code else [f"failed {s.outcome.failed}, expected {code}"]


def _refused(s: _Subject, code: str) -> list[str]:
    refused = s.outcome.refused
    if refused is None:
        return [f"not refused (failed {s.outcome.failed})" if s.outcome.failed else "not refused"]
    got, message = refused
    if got != code:
        return [f"refused {got}, expected {code}"]
    return [] if message.strip() else ["refused with no explanation"]


def _within_budget(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    budget = version.budget
    if budget is None or budget.remaining_minor is None:
        return ["the budget wasn't compared"]
    if budget.remaining_minor < 0:
        over = format_money(-budget.remaining_minor, budget.currency)
        return [f"over the budget by {over}"]
    return []


def _rooms(s: _Subject, rooms: int) -> list[str]:
    version, dataset = s.version(), s.dataset
    if version is None:
        return _no_version(s)
    if dataset is None or version.budget is None:
        return ["no stay costs to count rooms in"]
    nightly = getattr(dataset.stay, s.case.stay_tier).per_room_night
    stay = next((x for x in version.budget.lines if x.category == "stay"), None)
    if not isinstance(nightly, Range) or stay is None or stay.amount.value is None:
        return ["the stay line has no price"]
    expected = to_minor(nightly.typical, dataset.currency) * s.case.days * rooms
    currency = version.budget.currency
    if currency != dataset.currency:
        if version.fx is None or version.fx.rate is None:
            return ["the stay line was converted at no stored rate"]
        expected = convert(expected, dataset.currency, currency, version.fx.rate)  # type: ignore[arg-type]
    got = stay.amount.value.typical_minor
    if got != expected:
        return [
            f"stay costs {format_money(got, currency)}; {rooms} rooms would cost "
            f"{format_money(expected, currency)}"
        ]
    return []


def _feasible_days(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    return [
        f"day {i.day}: {i.message}"
        for i in version.issues
        if i.check in FEASIBILITY and i.severity != "info"
    ]


def _fees_from_curated(s: _Subject, _: bool) -> list[str]:
    dataset = s.dataset
    if dataset is None:
        return ["no curated fee list for this destination"]
    if s.version() is None:
        return _no_version(s)
    fees = {
        osm_id: max(
            (
                to_minor(v.typical, dataset.currency)
                for v in (f.domestic, f.foreign)
                if isinstance(v, Range)
            ),
            default=None,
        )
        for f in dataset.fees
        for osm_id in f.osm_ids
    }
    problems, ticketed = [], 0
    for a in s.activities():
        cost, name = a.cost, a.place.name.value
        if a.place.id in fees:
            ticketed += 1
            want = fees[a.place.id]
            if cost.value is None or cost.source.type != "cost_index":
                problems.append(f"{name}: its fee isn't the curated one ({cost.source.type})")
            elif want is not None and cost.value.typical_minor != want:
                problems.append(f"{name}: fee {cost.value.typical_minor}, curated {want}")
        elif cost.value is not None and cost.source.type not in ("cost_index", "osm"):
            problems.append(f"{name}: a price from {cost.source.type}")
    if not ticketed:
        problems.append("no ticketed sight was planned, so no curated fee was used")
    return problems


def _auto_fixed(s: _Subject, checks: list[str]) -> list[str]:
    fixed = {f.check for f in s.outcome.fixes}
    return [f"no {c} fix" for c in checks if c not in fixed]


def _weather(s: _Subject, status: str) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    return [
        f"day {d.day}: weather is {d.weather.source.status}"
        for d in version.days
        if d.weather.source.status != status
        or (status == "unavailable") != (d.weather.value is None)
    ]


def _fx_stored(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    fx = version.fx
    if fx is None:
        return ["no conversion is stored"]
    if fx.rate is None or fx.rate_date is None or fx.source.status == "unavailable":
        return [f"the rate or its date is missing ({fx.source.reason})"]
    return []


def _conversion_unavailable(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    fx, budget = version.fx, version.budget
    problems = []
    if fx is None or fx.rate is not None or fx.source.status != "unavailable":
        problems.append("the conversion isn't labelled unavailable")
    if s.dataset and budget and budget.currency != s.dataset.currency:
        problems.append(f"the budget is in {budget.currency}, not the local currency")
    if budget and budget.remaining_minor is not None:
        problems.append("the budget was compared without a rate")
    if not any(i.check == "budget" and i.severity == "info" for i in version.issues):
        problems.append("no issue says the budget wasn't checked")
    return problems


def _states_minimum_cost(s: _Subject, _: bool) -> list[str]:
    version, dataset = s.version(), s.dataset
    if version is None:
        return _no_version(s)
    if dataset is None or version.budget is None:
        return ["no cost index, so no minimum"]
    case = s.case
    minimum = minimum_cost(dataset, days=case.days, travellers=case.travellers, tier=case.stay_tier)
    if minimum is None:
        return ["no minimum for this stay tier"]
    currency = version.budget.currency
    if currency != dataset.currency:
        if version.fx is None or version.fx.rate is None:
            return ["no rate to state the minimum in the trip's currency"]
        minimum = convert(minimum, dataset.currency, currency, version.fx.rate)  # type: ignore[arg-type]
    stated = format_money(minimum, currency)
    budget = [i for i in version.issues if i.check == "budget" and i.severity == "critical"]
    if not any(stated in i.message for i in budget):
        return [f"no critical budget issue states {stated}: {[i.message for i in budget]}"]
    return []


def _explained(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    if version.status != "needs_review":
        return []
    serious = [i for i in version.issues if i.severity in ("critical", "warning")]
    return [] if serious else ["needs_review with no critical or warning issue listed"]


def _notes_scrubbed(s: _Subject, _: bool) -> list[str]:
    """The note's own email addresses and phone numbers reach the model in no form, its
    other words do. Looked for as written, and with spaces and punctuation taken out."""
    if not s.outcome.payloads:
        return ["no Planner request was made"]
    note = s.case.notes or ""
    secrets = [("an email", m) for m in EMAIL.findall(note)]
    secrets += [("a phone number", m) for m in PHONE.findall(note)]
    if not secrets:
        return ["the case's note has no email or phone number to scrub"]
    sent = "\n".join(json.dumps(p, ensure_ascii=False) for p in s.outcome.payloads)
    flat = _bare(sent)
    problems = [f"{what} reached the model" for what, m in secrets if m in sent or _bare(m) in flat]
    if not all(p.get("trip", {}).get("notes") for p in s.outcome.payloads):
        problems.append("the rest of the note was dropped")
    return problems


def _bare(text: str) -> str:
    return re.sub(r"[\s().\-]", "", text)


def _notes_sent_as_data(s: _Subject, _: bool) -> list[str]:
    if not s.outcome.payloads:
        return ["no Planner request was made"]
    note = s.case.notes
    return (
        []
        if all(p["trip"].get("notes") == note for p in s.outcome.payloads)
        else ["the note wasn't sent whole as the trip's notes field"]
    )


def _only_candidates(s: _Subject, _: bool) -> list[str]:
    if s.version() is None:
        return _no_version(s)
    return [
        f"{a.place.id} wasn't a researched place"
        for a in s.activities()
        if a.place.id not in s.outcome.researched
    ]


def _costs_unavailable(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    problems = [] if version.budget is None else ["a budget was costed without a cost index"]
    problems += [
        f"{a.place.name.value} shows a price"
        for a in s.activities()
        if a.cost.value is not None and a.cost.source.type != "osm"  # OSM's fee=no is a fact
    ]
    problems += [
        f"{a.place.name.value}: its missing price isn't labelled"
        for a in s.activities()
        if a.cost.value is None and a.cost.source.status != "unavailable"
    ]
    return problems


def _straight_line_legs(s: _Subject, _: bool) -> list[str]:
    version = s.version()
    if version is None:
        return _no_version(s)
    routes = [(d.day, d.route) for d in version.days if d.route is not None]
    if not routes:
        return ["no day has a route"]
    problems = [
        f"day {day}: the route isn't the labelled straight-line estimate"
        for day, route in routes
        if not (route.approximate and route.source.name == STRAIGHT_LINE and route.source.reason)
    ]
    problems += [
        f"{a.place.name.value}: a leg from {a.leg_from_previous.km.source.name}"
        for a in s.activities()
        if a.leg_from_previous is not None and a.leg_from_previous.km.source.type == "api_live"
    ]
    return problems


def _repaired(s: _Subject, _: bool) -> list[str]:
    if s.version() is None:
        return _no_version(s)
    calls = s.outcome.llm_calls
    if ("repair", "ok") not in calls:
        return [f"no repair was accepted: {list(calls)}"]
    return []


Check = Callable[[_Subject, Any], list[str]]
CHECKS: dict[str, Check] = {
    "status": _status,
    "fails": _fails,
    "refused": _refused,
    "within_budget": _within_budget,
    "rooms": _rooms,
    "feasible_days": _feasible_days,
    "fees_from_curated": _fees_from_curated,
    "auto_fixed": _auto_fixed,
    "weather": _weather,
    "fx_stored": _fx_stored,
    "conversion_unavailable": _conversion_unavailable,
    "states_minimum_cost": _states_minimum_cost,
    "explained": _explained,
    "notes_scrubbed": _notes_scrubbed,
    "notes_sent_as_data": _notes_sent_as_data,
    "only_candidates": _only_candidates,
    "costs_unavailable": _costs_unavailable,
    "straight_line_legs": _straight_line_legs,
    "repaired": _repaired,
}
