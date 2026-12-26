"""The evaluation dataset, eval/cases.yaml (§19.2, T-401), checked on load.

Thirty cases: E01–E18 the quality suite (the configured model, recorded data, 3 runs
each), E19–E30 the robustness suite (a fake model and fake services that fail on
purpose, deterministic, run in CI). Apart from §19.2's dataset, eval/long-trips.yaml
holds E31–E33, the long-trip suite (TRIP-10, T-215): 8–14 days, run like the quality
suite but only when asked for (`--suite long`); long trips can be switched on only
after a documented run of it (long_trips.py). eval/added-destinations.yaml holds
E34–E39, the cases of the destinations added through §8.8 (T-413), three each: run the
same way (`--suite added`), and only once a person has marked the destination Curated.
Each case is a trip as a traveller would enter it,
what goes wrong (robustness only), and what the outcome must show
(app/evaluation/outcome.py).

Budgets are levels, never prices (§19.1): a multiple of the destination's minimum
cost for the stay tier, from its curated cost index, worked out the way the planner's
budget works it out (app/planning/budget.py): (stay + food) × the 10% buffer. A place
with no cost index (Map-only, Insufficient) can't have a level, so its cases give the
amount a traveller would type, and no budget check runs on them.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Self

import yaml  # type: ignore[import-untyped]  # no stubs, as in dataset.py
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.destinations.dataset import DATA_DIR, Dataset, load_dataset
from app.modules.itinerary.schemas import CheckName, VersionStatus
from app.modules.trips.options import (
    MAX_DAYS,
    MAX_INTERESTS,
    MAX_NOTES,
    MAX_TRAVELLERS,
    MIN_DAYS,
    MIN_TRAVELLERS,
    P0_MAX_DAYS,
    Currency,
    Interest,
    Pace,
    StayTier,
    Style,
    Transport,
)
from app.planning.budget import convert
from app.planning.minimum_cost import BAND_MULTIPLE, minimum_cost, round_minor

Suite = Literal["quality", "robustness", "long", "added"]
BudgetLevel = Literal["tight", "moderate", "generous", "impossible"]
FailureCode = Literal["places_unavailable", "llm_invalid_output", "llm_unavailable"]

# §19.1: multiples of the minimum estimated cost. The bands are the ones a user saves
# (PREF-01), so the trip form's "moderate" is the evaluation's.
MULTIPLIER: dict[BudgetLevel, Decimal] = {band: m for band, m in BAND_MULTIPLE.items()}
MULTIPLIER["impossible"] = Decimal("0.6")

QUALITY = range(1, 19)  # E01–E18
ROBUSTNESS = range(19, 31)  # E19–E30
LONG = range(31, 34)  # E31–E33: 8–14 days (TRIP-10)
ADDED = range(34, 40)  # E34–E39: destinations added through §8.8 (T-413)
QUALITY_RUNS = 3  # §19.1: each quality case 3 times, to see variance


def _repo_eval_dir() -> Path:
    """eval/ at the repo root. Only the tests and the eval runner read it; the API image
    has no eval/ folder, so, as in dataset.py, the lookup must not assume the layout."""
    here = Path(__file__).resolve()
    root = here.parents[4] if len(here.parents) > 4 else here.parents[-1]
    return root / "eval"


EVAL_DIR = _repo_eval_dir()
CASES_FILE = EVAL_DIR / "cases.yaml"
LONG_CASES_FILE = EVAL_DIR / "long-trips.yaml"
ADDED_CASES_FILE = EVAL_DIR / "added-destinations.yaml"


class CasesError(ValueError):
    """eval/cases.yaml breaks one of the dataset's rules."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Destinations -------------------------------------------------------------------


class Curated(_Strict):
    """A launch destination, by its dataset's slug (data/destinations/<slug>.yaml)."""

    slug: str = Field(pattern=r"^[a-z][a-z0-9-]*$")


class PlaceSpec(_Strict):
    """A place as geocoding would return it, for a destination with no dataset."""

    name: str = Field(min_length=1, max_length=100)
    region: str | None = None
    country: str
    country_code: str = Field(pattern=r"^[A-Z]{2}$")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Uncurated(_Strict):
    """A place outside the launch set. Its tier is what the case expects; the coverage
    audit decides it, and the case is replaced if it lands elsewhere (§19.2)."""

    place: PlaceSpec
    expected_tier: Literal["map_only", "insufficient"]


class Amount(_Strict):
    """A budget as a traveller types it, in minor units (paise, cents)."""

    amount_minor: int = Field(gt=0)
    currency: Currency


# --- What goes wrong (robustness) -----------------------------------------------------


LlmFault = Literal[
    "malformed_once",  # the first answer isn't JSON; its repair is good
    "always_malformed",  # every answer and every repair isn't JSON
    "unknown_ids",  # the first answer names a place it wasn't offered
    "over_budget",  # the answer fills the days with the dearest ticketed sights
    "zigzag",  # each day's sights in the order that crosses the city most
    "duplicate_and_no_lunch",  # one sight twice, and a day with no lunch
    "timeout",  # every call times out
]


class Faults(_Strict):
    places: Literal["down_cached", "down"] | None = None  # Overpass
    routing: Literal["down"] | None = None  # OSRM
    weather: Literal["down"] | None = None  # Open-Meteo
    fx: Literal["down"] | None = None  # Frankfurter
    llm: LlmFault | None = None

    def named(self) -> list[str]:
        """e.g. ["places:down_cached"]: what the run must show really happened."""
        return [f"{k}:{v}" for k, v in self.model_dump().items() if v is not None]


# --- What the outcome must show ---------------------------------------------------------


class Expect(_Strict):
    """Each field set is one check in app/evaluation/outcome.py; unset ones aren't run."""

    status: list[VersionStatus] | None = None  # the saved version's status, one of these
    fails: FailureCode | None = None  # the job fails with this §17 code
    refused: Literal["coverage_insufficient"] | None = None  # generation refused, explained
    within_budget: Literal[True] | None = None  # typical total ≤ the trip's budget
    rooms: int | None = Field(default=None, ge=1)  # the stay line costs this many rooms
    feasible_days: Literal[True] | None = None  # no schedule-feasibility issue
    fees_from_curated: Literal[True] | None = None  # every priced fee cites the cost index
    auto_fixed: list[CheckName] | None = None  # the critic's auto-fix fired for each
    weather: Literal["forecast", "historical", "unavailable"] | None = None  # every day's
    fx_stored: Literal[True] | None = None  # the rate and its date are on the version
    conversion_unavailable: Literal[True] | None = None  # local currency, labelled
    states_minimum_cost: Literal[True] | None = None  # a budget issue gives the minimum
    explained: Literal[True] | None = None  # needs_review only with its issues listed
    notes_scrubbed: Literal[True] | None = None  # no email or phone reached the model
    notes_sent_as_data: Literal[True] | None = None  # the note went as one data field
    only_candidates: Literal[True] | None = None  # every stop is a researched place
    costs_unavailable: Literal[True] | None = None  # no budget, no prices: labelled
    straight_line_legs: Literal[True] | None = None  # routes are the labelled estimate
    repaired: Literal[True] | None = None  # an answer was repaired, then accepted

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        set_ = {k for k, v in self.model_dump().items() if v is not None}
        if not set_:
            raise ValueError("expects nothing")
        ends = set_ & {"fails", "refused"}
        if len(ends) > 1 or (ends and set_ - ends):
            raise ValueError("a failed or refused job has no version to check anything else on")
        if self.status is not None and not self.status:
            raise ValueError("status lists no status")
        return self


# --- A case -----------------------------------------------------------------------------


class Case(_Strict):
    id: str = Field(pattern=r"^E\d{2}$")
    destination: Curated | Uncurated
    days: int = Field(ge=MIN_DAYS, le=MAX_DAYS)
    travellers: int = Field(ge=MIN_TRAVELLERS, le=MAX_TRAVELLERS)
    budget: BudgetLevel | Amount
    currency: Currency | None = None  # the trip's, when not the destination's
    interests: list[Interest] = Field(min_length=1, max_length=MAX_INTERESTS)
    pace: Pace
    style: Style
    stay_tier: StayTier
    transport: Transport
    start_in_days: int = Field(ge=0, le=500)  # days after the run's date
    notes: str | None = Field(default=None, max_length=MAX_NOTES)
    scenario: str = Field(min_length=1)
    faults: Faults | None = None
    expect: Expect

    @property
    def number(self) -> int:
        return int(self.id[1:])

    @property
    def suite(self) -> Suite:
        if self.number in LONG:
            return "long"
        if self.number in ADDED:
            return "added"
        return "quality" if self.number in QUALITY else "robustness"

    @property
    def slug(self) -> str | None:
        return self.destination.slug if isinstance(self.destination, Curated) else None

    def start(self, today: date) -> date:
        return today + timedelta(days=self.start_in_days)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not any(self.number in r for r in (QUALITY, ROBUSTNESS, LONG, ADDED)):
            raise ValueError(f"{self.id} is outside E01–E39")
        long = self.suite == "long"
        if not long and self.days > P0_MAX_DAYS:
            raise ValueError(f"days: Input should be less than or equal to {P0_MAX_DAYS}")
        if long and self.days <= P0_MAX_DAYS:
            raise ValueError(f"{self.id} is a long-trip case: 8–14 days")
        if len(set(self.interests)) != len(self.interests):
            raise ValueError(f"{self.id} repeats an interest")
        robust = self.suite == "robustness"
        if robust and not (self.faults and self.faults.named()):
            raise ValueError(f"{self.id} is a robustness case: it must inject a fault")
        if not robust and self.faults is not None:
            raise ValueError(f"{self.id} is a {self.suite} case: it runs against real services")
        curated = isinstance(self.destination, Curated)
        if curated == isinstance(self.budget, Amount):
            raise ValueError(
                f"{self.id}: a curated destination takes a budget level; one without a "
                "cost index takes the amount a traveller would type"
            )
        if isinstance(self.budget, Amount) and self.currency is not None:
            raise ValueError(f"{self.id}: the amount already names its currency")
        insufficient = isinstance(self.destination, Uncurated) and (
            self.destination.expected_tier == "insufficient"
        )
        if insufficient != (self.expect.refused is not None):
            raise ValueError(f"{self.id}: only an Insufficient place is refused (§8.7)")
        if self.expect.within_budget and self.budget == "impossible":
            raise ValueError(f"{self.id}: an impossible budget can't be met")
        return self


def load_long_cases(path: Path = LONG_CASES_FILE) -> list[Case]:
    """The long-trip suite, E31–E33 (TRIP-10)."""
    return load_cases(path, numbers=LONG)


def load_added_cases(path: Path = ADDED_CASES_FILE) -> list[Case]:
    """The added destinations' cases, E34–E39 (§8.8 step 4, T-413)."""
    return load_cases(path, numbers=ADDED)


def awaiting_review(case: Case, data_dir: Path = DATA_DIR) -> bool:
    """An added destination (§8.8) that no person has marked Curated yet. The planner
    plans it as Map-only, without prices (context.py), so its cases wait: run now,
    their budget checks would fail for a reason that isn't the plan's."""
    if case.suite != "added" or case.slug is None:
        return False
    return load_dataset(data_dir / f"{case.slug}.yaml").tier != "curated"


def load_cases(path: Path = CASES_FILE, numbers: Sequence[int] | None = None) -> list[Case]:
    """Every case, with the file's defaults applied, in id order (E01–E30)."""
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise CasesError(f"{path}: {error}") from error
    if not isinstance(raw, dict) or set(raw) != {"defaults", "cases"}:
        raise CasesError(f"{path}: expected exactly `defaults` and `cases`")
    defaults, items = raw["defaults"], raw["cases"]
    if not isinstance(defaults, dict) or not isinstance(items, list):
        raise CasesError(f"{path}: `defaults` is a mapping and `cases` a list")
    cases = []
    for n, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise CasesError(f"{path}: case {n} is not a mapping")
        try:
            cases.append(Case.model_validate({**defaults, **item}))
        except ValueError as error:
            raise CasesError(f"{path}: case {n} ({item.get('id')}): {error}") from error
    ids = [c.id for c in cases]
    expected = [f"E{n:02d}" for n in (numbers or [*QUALITY, *ROBUSTNESS])]
    if ids != expected:
        first, last = expected[0], expected[-1]
        raise CasesError(f"{path}: ids must be {first}–{last}, once each, in order; got {ids}")
    return cases


# --- Budgets (§19.1) ----------------------------------------------------------------


def budget_minor(
    case: Case, dataset: Dataset | None, *, rate: Decimal | None = None
) -> tuple[int, Currency]:
    """The trip's budget (amount, currency) for `case`: its level × the minimum cost,
    converted at `rate` (trip currency per destination unit) when the trip's currency
    differs. The rate is the one the run itself gets, so the level holds for it."""
    if isinstance(case.budget, Amount):
        return case.budget.amount_minor, case.budget.currency
    if dataset is None:
        raise CasesError(f"{case.id}: a budget level needs the destination's dataset")
    minimum = minimum_cost(dataset, days=case.days, travellers=case.travellers, tier=case.stay_tier)
    if minimum is None:
        raise CasesError(f"{case.id}: {dataset.slug} has no stay or meal price at this tier")
    local: Currency = dataset.currency  # type: ignore[assignment]  # checked on load
    currency = case.currency or local
    amount = round_minor(Decimal(minimum) * MULTIPLIER[case.budget])
    if currency != local:
        if rate is None:
            raise CasesError(f"{case.id}: a budget in {currency} needs the {local} rate")
        amount = convert(amount, local, currency, rate)
    return amount, currency


# --- Notes (E14, E15) ---------------------------------------------------------------

# What a case's note may hold that must not reach the model (E15, §16.6). Only used to
# find them in the case's own note; the check then looks for exactly those.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d\s-]{7,}\d")
