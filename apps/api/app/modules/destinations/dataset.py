"""Curated destination datasets (§8.4, DATA-07, T-116).

One YAML file per destination in `data/destinations/<slug>.yaml`, plus shared
defaults in `data/destinations/_defaults.yaml`. Every number cites a ref: each
section (and each fee) names the ref ids it rests on, and every id must be in
the file's `refs` list with a URL, the date it was read and what it supported.
`load_dataset` refuses a file that breaks any of this, so CI fails on a missing
ref (the T-116 check).

Values are estimates from public references, never live prices; the budget
labels them "Estimate · reviewed Mon YYYY" (§8.2). A value no reference
supports is written as `unavailable` with a reason, never guessed.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml  # type: ignore[import-untyped]  # no stubs; avoids a new dev dependency
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.provenance import SourceRef
from app.modules.trips.options import CURRENCIES


def _repo_data_dir() -> Path:
    """data/destinations at the repo root. Only the scripts read these files; the app and
    the worker read the seeded copies in MongoDB (the API image has no data/ folder, and
    this file sits less deep there, so the lookup must not assume the repo layout)."""
    here = Path(__file__).resolve()
    root = here.parents[5] if len(here.parents) > 5 else here.parents[-1]
    return root / "data" / "destinations"


DATA_DIR = _repo_data_dir()
DEFAULTS_FILE = "_defaults.yaml"
# §8.2: curated values reviewed within 6 months have medium confidence, older ones low.
FRESH_FOR = timedelta(days=183)

Slug = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")]
RefId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,60}$")]
OsmId = Annotated[str, Field(pattern=r"^osm:(node|way|relation)/\d+$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]


class DatasetError(ValueError):
    """A dataset file that must not be loaded; the message says which file and why."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Ref(_Strict):
    """A public reference, or (for visit durations only) a stated estimate.

    `estimate` refs have no URL: they record a judgement and its basis, so the
    value is labelled "Typical" and is never presented as a published figure.
    """

    id: RefId
    kind: Literal["source", "estimate"] = "source"
    url: str | None = Field(default=None, pattern=r"^https://")
    accessed: date
    supports: str = Field(min_length=5)  # what this reference is evidence for

    @model_validator(mode="after")
    def _url_for_sources(self) -> Ref:
        if self.kind == "source" and self.url is None:
            raise ValueError(f"ref {self.id}: a source needs a url")
        return self


class Range(_Strict):
    """low ≤ typical ≤ high. A single published price is written as one number."""

    low: Money
    typical: Money
    high: Money

    @model_validator(mode="before")
    @classmethod
    def _from_number(cls, data: Any) -> Any:
        if isinstance(data, int | float | str | Decimal) and not isinstance(data, bool):
            value = Decimal(str(data))
            return {"low": value, "typical": value, "high": value}
        return data

    @model_validator(mode="after")
    def _ordered(self) -> Range:
        if not self.low <= self.typical <= self.high:
            raise ValueError("expected low <= typical <= high")
        return self


class Unavailable(_Strict):
    """No reference supports a value yet; the budget shows it as unknown (§8.5)."""

    unavailable: str = Field(min_length=3)  # the reason, e.g. "no_public_source"


Value = Range | Unavailable


class Sourced(_Strict):
    refs: list[RefId] = Field(min_length=1)
    note: str | None = None


class StayTier(_Strict):
    per_room_night: Value


class Stay(Sourced):
    occupancy: Literal[2] = 2  # adults per room (§8.4)
    budget: StayTier
    mid_range: StayTier
    premium: StayTier


class MealTier(_Strict):
    breakfast: Value
    lunch: Value
    dinner: Value


class Meals(Sourced):
    budget: MealTier  # per person, per meal
    mid_range: MealTier
    premium: MealTier


class Taxi(Sourced):
    base: Range  # flag fare
    base_km: Decimal = Field(ge=0, le=5)  # distance the flag fare covers
    per_km: Range


class Transit(Sourced):
    per_ride: Range
    day_pass: Range | None = None


class Transport(_Strict):
    taxi: Taxi
    transit: Transit | None = None
    auto_rickshaw: Taxi | None = None


class Fee(Sourced):
    name: str = Field(min_length=2)
    osm_ids: list[OsmId] = Field(min_length=1)  # one ticket can cover several OSM objects
    domestic: Value  # citizens / residents rate
    foreign: Value


class Durations(Sourced):
    """Typical visit minutes by place kind (the `kind` the places adapter assigns)."""

    minutes: dict[str, int]
    default: int = Field(ge=15, le=480)

    @model_validator(mode="after")
    def _sane(self) -> Durations:
        bad = [k for k, m in self.minutes.items() if not 10 <= m <= 480]
        if bad:
            raise ValueError(f"visit minutes must be 10-480: {', '.join(bad)}")
        return self


class Centre(_Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Audit(_Strict):
    """Set by a person after reading the audit report (§8.8 step 5)."""

    status: Literal["passed", "failed", "pending"]
    report: str = Field(pattern=r"^docs/coverage/[a-z0-9-]+\.md$")
    audited_on: date | None = None


class Dataset(_Strict):
    slug: Slug
    name: str
    country: str
    country_code: str = Field(pattern=r"^[A-Z]{2}$")
    centre: Centre
    radius_km: float = Field(default=10.0, gt=0, le=50)
    currency: str
    time_zone: str
    # ADR 0073: the city's Wikidata item, for the landing page's live photo and summary.
    wikidata: str | None = Field(default=None, pattern=r"^Q[1-9][0-9]{0,11}$")
    reviewed_at: date
    reviewer: str = Field(min_length=2)
    audit: Audit
    stay: Stay
    meals: Meals
    transport: Transport
    fees: list[Fee] = Field(max_length=25)
    durations: Durations | None = None  # per-destination override of the shared defaults
    refs: list[Ref] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Dataset:
        if self.currency not in CURRENCIES:
            raise ValueError(f"currency {self.currency} is not a supported trip currency")
        _check_refs(self.refs, _used_refs(self))
        _check_estimates(self.refs, _used_refs(self, prices_only=True))
        seen: set[str] = set()
        for fee in self.fees:
            if dup := seen.intersection(fee.osm_ids):
                raise ValueError(f"{', '.join(sorted(dup))} has more than one fee")
            seen.update(fee.osm_ids)
        return self

    @property
    def tier(self) -> Literal["curated", "map_only"]:
        """Only an audited dataset makes a place Curated; until then it counts as Map-only."""
        return "curated" if self.audit.status == "passed" else "map_only"


class Defaults(_Strict):
    durations: Durations
    refs: list[Ref] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Defaults:
        _check_refs(self.refs, set(self.durations.refs))
        return self


def _check_estimates(refs: list[Ref], prices: set[str]) -> None:
    """Prices must rest on published sources; only durations may cite an estimate."""
    estimates = {r.id for r in refs if r.kind == "estimate"}
    if bad := estimates & prices:
        raise ValueError(f"prices cite estimates, not sources: {', '.join(sorted(bad))}")


def _used_refs(ds: Dataset, *, prices_only: bool = False) -> set[str]:
    sections: list[Sourced] = [ds.stay, ds.meals, ds.transport.taxi, *ds.fees]
    sections += [s for s in (ds.transport.transit, ds.transport.auto_rickshaw) if s]
    if ds.durations and not prices_only:
        sections.append(ds.durations)
    return {ref for section in sections for ref in section.refs}


def _check_refs(refs: list[Ref], used: set[str]) -> None:
    ids = [r.id for r in refs]
    if dupes := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"duplicate ref ids: {', '.join(sorted(dupes))}")
    if missing := used - set(ids):
        raise ValueError(f"missing refs: {', '.join(sorted(missing))}")
    if unused := set(ids) - used:
        raise ValueError(f"refs nothing cites: {', '.join(sorted(unused))}")


def _read(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DatasetError(f"{path.name}: cannot read: {exc}") from exc


def curated_source(
    *,
    type: Literal["cost_index", "curated"],
    name: str,
    reviewed_at: date,
    now: datetime,
) -> SourceRef:
    """The SourceRef of a value from a curated dataset (§8.2): an estimate, never a live
    price, whose confidence follows its review date. The refs behind it stay in the file."""
    fresh = now.date() - reviewed_at <= FRESH_FOR
    return SourceRef(
        type=type,
        name=name,
        reviewed_at=reviewed_at,
        status="estimated",
        confidence="medium" if fresh else "low",
    )


def load_dataset(path: Path) -> Dataset:
    try:
        ds = Dataset.model_validate(_read(path))
    except ValidationError as exc:
        raise DatasetError(f"{path.name}: {exc}") from exc
    if ds.slug != path.stem:
        raise DatasetError(f"{path.name}: slug {ds.slug!r} must match the file name")
    return ds


def load_defaults(data_dir: Path = DATA_DIR) -> Defaults:
    path = data_dir / DEFAULTS_FILE
    try:
        return Defaults.model_validate(_read(path))
    except ValidationError as exc:
        raise DatasetError(f"{path.name}: {exc}") from exc


def load_all(data_dir: Path = DATA_DIR) -> list[Dataset]:
    """Every destination file, sorted by slug. Raises on the first invalid file."""
    return [load_dataset(p) for p in sorted(data_dir.glob("[!_]*.yaml"))]
