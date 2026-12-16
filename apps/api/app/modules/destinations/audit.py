"""Coverage audit (DATA-10, §8.8 step 1, T-116).

Reports a destination's data completeness and the tier its map data supports:
place counts per category, the share of attractions with a `wikidata` tag and
with `opening_hours`, sample routes, currency support, which curated fees match
a place on the map, and which curated values are still unavailable.

This module only judges data it is given; `scripts/audit_coverage.py` fetches
it and writes the report to `docs/coverage/<slug>.md`. A person reads the report
and sets the dataset's `audit.status` (§8.8 step 5): the audit never marks a
destination Curated by itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.integrations.base import Unavailable
from app.integrations.fx import FxRate
from app.integrations.places import Place, PlacesResult
from app.integrations.routing import Matrix
from app.modules.destinations.coverage import MIN_ATTRACTIONS, MIN_FOOD, tier_from_counts
from app.modules.destinations.dataset import Dataset, MealTier, Value
from app.modules.destinations.dataset import Unavailable as NoValue


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str
    blocking: bool = True  # a failed blocking check fails the audit


@dataclass(frozen=True)
class AuditResult:
    slug: str
    name: str
    run_at: datetime
    checks: list[Check]
    counts: dict[str, int] = field(default_factory=dict)
    kinds: dict[str, int] = field(default_factory=dict)
    wikidata_share: float | None = None
    hours_share: float | None = None
    fees_matched: list[str] = field(default_factory=list)
    fees_unmatched: list[str] = field(default_factory=list)
    missing_values: list[str] = field(default_factory=list)
    routes: list[str] = field(default_factory=list)
    places_source: str | None = None

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks if c.blocking)

    @property
    def map_tier(self) -> str | None:
        if "attraction" not in self.counts:
            return None
        return tier_from_counts(self.counts["attraction"], self.counts.get("food", 0))


def _share(places: list[Place], tag: str) -> float | None:
    return sum(1 for p in places if p.tags.get(tag)) / len(places) if places else None


def missing_values(ds: Dataset) -> list[str]:
    """Curated values written as `unavailable`; the budget will show them as unknown."""
    missing: list[str] = []

    def check(label: str, value: Value) -> None:
        if isinstance(value, NoValue):
            missing.append(f"{label} ({value.unavailable})")

    for tier in ("budget", "mid_range", "premium"):
        check(f"stay {tier}", getattr(ds.stay, tier).per_room_night)
        meals: MealTier = getattr(ds.meals, tier)
        for meal in ("breakfast", "lunch", "dinner"):
            check(f"{meal} {tier}", getattr(meals, meal))
    for fee in ds.fees:
        check(f"{fee.name} domestic fee", fee.domestic)
        check(f"{fee.name} foreign fee", fee.foreign)
    return missing


def _fee_matches(ds: Dataset, places: list[Place]) -> tuple[list[str], list[str]]:
    on_map = {i for p in places for i in (p.id, *p.also_ids)}
    matched = [f.name for f in ds.fees if on_map.intersection(f.osm_ids)]
    unmatched = [f.name for f in ds.fees if not on_map.intersection(f.osm_ids)]
    return matched, unmatched


def _routes(matrix: Matrix, labels: list[str]) -> list[str]:
    lines = []
    for j in range(1, len(labels)):
        km = matrix.distance_m[0][j] / 1000
        minutes = matrix.duration_s[0][j] / 60
        approx = (
            " (straight-line estimate)"
            if matrix.approximate or (0, j) in matrix.approximate_pairs
            else ""
        )
        lines.append(f"{labels[0]} → {labels[j]}: {km:.1f} km, {minutes:.0f} min by car{approx}")
    return lines


def audit(
    ds: Dataset,
    *,
    places: PlacesResult | Unavailable,
    matrix: Matrix | None,
    route_labels: list[str],
    fx: FxRate | Unavailable,
    run_at: datetime,
) -> AuditResult:
    checks = [Check("Dataset", True, "Schema valid; every value cites a reference.")]
    result: dict[str, object] = {}

    if isinstance(places, Unavailable):
        checks.append(
            Check("Map data", False, f"OpenStreetMap places could not be read: {places.message}")
        )
    else:
        attractions = [p for p in places.places if p.category == "attraction"]
        kinds: dict[str, int] = {}
        for p in attractions:
            kinds[p.kind] = kinds.get(p.kind, 0) + 1
        counts = {k: int(v) for k, v in places.counts.items()}
        n_sights, n_food = counts.get("attraction", 0), counts.get("food", 0)
        detail = (
            f"{n_sights} attractions and {n_food} food places within "
            f"{places.radius_m / 1000:.0f} km (minimum {MIN_ATTRACTIONS} and {MIN_FOOD})."
        )
        checks.append(Check("Map data", n_sights >= MIN_ATTRACTIONS and n_food >= MIN_FOOD, detail))
        matched, unmatched = _fee_matches(ds, places.places)
        checks.append(
            Check(
                "Fees on the map",
                not unmatched,
                f"{len(matched)} of {len(ds.fees)} curated fees match a place found on the map"
                + (f"; not found: {', '.join(unmatched)}." if unmatched else "."),
                blocking=False,
            )
        )
        result.update(
            counts=counts,
            kinds=dict(sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))),
            wikidata_share=_share(attractions, "wikidata"),
            hours_share=_share(attractions, "opening_hours"),
            fees_matched=matched,
            fees_unmatched=unmatched,
            places_source=f"{places.places[0].source.name if places.places else 'OpenStreetMap'}, "
            f"retrieved {places.retrieved_at:%Y-%m-%d %H:%M} UTC",
        )

    if matrix is None:
        checks.append(Check("Routes", False, "No sample route could be computed."))
    else:
        checks.append(
            Check(
                "Routes",
                not matrix.approximate,
                "Road routes from OSRM."
                if not matrix.approximate
                else "OSRM was unavailable; straight-line estimates only.",
            )
        )
        result["routes"] = _routes(matrix, route_labels)

    if isinstance(fx, Unavailable):
        checks.append(Check("Currency", False, f"{ds.currency} has no exchange rate: {fx.message}"))
    else:
        checks.append(
            Check(
                "Currency",
                True,
                f"1 {fx.base} = {fx.rate} {fx.quote} (ECB reference rate, {fx.rate_date}).",
            )
        )

    missing = missing_values(ds)
    checks.append(
        Check(
            "Curated values",
            True,
            f"{len(missing)} values unavailable; the budget reports them as unknown."
            if missing
            else "All values present.",
            blocking=False,
        )
    )
    return AuditResult(
        slug=ds.slug,
        name=ds.name,
        run_at=run_at,
        checks=checks,
        missing_values=missing,
        **result,  # type: ignore[arg-type]
    )


def _pct(share: float | None) -> str:
    return "n/a" if share is None else f"{share:.0%}"


def render(result: AuditResult) -> str:
    """The Markdown report saved to docs/coverage/<slug>.md."""
    verdict = "PASSED" if result.passed else "FAILED"
    lines = [
        f"# Coverage audit: {result.name}",
        "",
        f"- Run: {result.run_at:%Y-%m-%d %H:%M} UTC (`scripts/audit_coverage.py {result.slug}`)",
        f"- Result: **{verdict}**",
        f"- Map tier from OSM counts alone: {result.map_tier or 'unknown'}",
        "- Curated status is set by a person in `data/destinations/"
        f"{result.slug}.yaml` (`audit.status`) after reading this report (§8.8).",
        "",
        "## Checks",
        "",
        "| Check | Result | Detail |",
        "| --- | --- | --- |",
    ]
    for c in result.checks:
        mark = "pass" if c.passed else ("fail" if c.blocking else "warning")
        lines.append(f"| {c.name} | {mark} | {c.detail} |")
    if result.counts:
        lines += [
            "",
            "## Map data",
            "",
            f"Source: {result.places_source}. © OpenStreetMap contributors (ODbL).",
            "",
            "| Category | Places |",
            "| --- | --- |",
            *(f"| {k} | {v} |" for k, v in result.counts.items()),
            "",
            f"- Attractions with a `wikidata` tag: {_pct(result.wikidata_share)}",
            f"- Attractions with `opening_hours`: {_pct(result.hours_share)}",
            "",
            "Attractions by kind: " + ", ".join(f"{k} {v}" for k, v in result.kinds.items()) + ".",
        ]
    if result.routes:
        lines += ["", "## Sample routes", "", *(f"- {r}" for r in result.routes)]
    lines += ["", "## Curated values unavailable", ""]
    lines += [f"- {m}" for m in result.missing_values] or ["None."]
    return "\n".join(lines) + "\n"
