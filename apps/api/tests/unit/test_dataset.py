"""T-116: curated datasets load, every value cites a ref, and the audit judges coverage."""

import copy
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

from app.core.provenance import SourceRef
from app.integrations.base import Unavailable
from app.integrations.fx import FxRate
from app.integrations.places import Place, PlacesResult
from app.integrations.routing import Matrix, Point
from app.modules.destinations.audit import audit, missing_values, render
from app.modules.destinations.dataset import (
    DATA_DIR,
    Dataset,
    DatasetError,
    Defaults,
    load_all,
    load_dataset,
    load_defaults,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from seed_destinations import defaults_document, document  # noqa: E402

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)


def jaipur() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load((DATA_DIR / "jaipur.yaml").read_text(encoding="utf-8"))
    return copy.deepcopy(raw)


def write(tmp_path: Path, data: dict[str, Any], name: str = "jaipur") -> Path:
    path = tmp_path / f"{name}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


# --- the real files (the T-116 check: "all 3 load; CI fails on a missing ref") ---

LAUNCH = ["jaipur", "kolkata", "singapore"]  # §8.6
ADDED = ["bangkok", "mumbai"]  # through §8.8 (T-413); Curated once a person approves


def test_every_dataset_loads() -> None:
    assert [d.slug for d in load_all()] == sorted(LAUNCH + ADDED)


def test_the_launch_destinations_are_curated() -> None:
    curated = {d.slug for d in load_all() if d.tier == "curated"}
    assert set(LAUNCH) <= curated


def test_shared_defaults_load_and_cover_every_place_kind() -> None:
    minutes = load_defaults().durations.minutes
    for kind in ("museum", "fort", "park", "zoo", "restaurant", "attraction"):
        assert kind in minutes


@pytest.mark.parametrize("slug", LAUNCH + ADDED)
def test_each_dataset_has_an_audit_report(slug: str) -> None:
    ds = load_dataset(DATA_DIR / f"{slug}.yaml")
    report = DATA_DIR.parents[1] / ds.audit.report
    assert report.is_file(), f"run scripts/audit_coverage.py {slug}"


# --- refs ---


def test_a_section_citing_a_missing_ref_is_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["meals"]["refs"] = ["numbeo", "no-such-ref"]
    with pytest.raises(DatasetError, match="missing refs: no-such-ref"):
        load_dataset(write(tmp_path, data))


def test_a_section_with_no_refs_is_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["fees"][0]["refs"] = []
    with pytest.raises(DatasetError, match="refs"):
        load_dataset(write(tmp_path, data))


def test_a_ref_nothing_cites_is_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["refs"].append(
        {
            "id": "spare",
            "url": "https://example.org",
            "accessed": "2026-12-16",
            "supports": "nothing",
        }
    )
    with pytest.raises(DatasetError, match="refs nothing cites: spare"):
        load_dataset(write(tmp_path, data))


def test_duplicate_ref_ids_are_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["refs"].append(dict(data["refs"][0]))
    with pytest.raises(DatasetError, match="duplicate ref ids"):
        load_dataset(write(tmp_path, data))


def test_a_source_needs_a_url(tmp_path: Path) -> None:
    data = jaipur()
    del data["refs"][0]["url"]
    with pytest.raises(DatasetError, match="a source needs a url"):
        load_dataset(write(tmp_path, data))


def test_prices_may_not_rest_on_an_estimate(tmp_path: Path) -> None:
    data = jaipur()
    data["refs"][0] = {**data["refs"][0], "kind": "estimate"}  # cleartrip-hotels, cited by stay
    with pytest.raises(DatasetError, match="prices cite estimates"):
        load_dataset(write(tmp_path, data))


# --- values ---


def test_a_single_number_is_an_exact_price() -> None:
    ds = load_dataset(DATA_DIR / "jaipur.yaml")
    fee = ds.fees[0].domestic
    assert (fee.low, fee.typical, fee.high) == (200, 200, 200)  # type: ignore[union-attr]


def test_a_range_must_be_ordered(tmp_path: Path) -> None:
    data = jaipur()
    data["meals"]["budget"]["lunch"] = {"low": 400, "typical": 350, "high": 700}
    with pytest.raises(DatasetError, match="low <= typical <= high"):
        load_dataset(write(tmp_path, data))


def test_negative_prices_are_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["fees"][0]["domestic"] = -1
    with pytest.raises(DatasetError):
        load_dataset(write(tmp_path, data))


def test_unknown_fields_are_refused(tmp_path: Path) -> None:
    data = jaipur()
    data["stay"]["budget"]["per_night"] = 100  # typo for per_room_night
    with pytest.raises(DatasetError, match="per_night"):
        load_dataset(write(tmp_path, data))


def test_one_place_cannot_have_two_fees(tmp_path: Path) -> None:
    data = jaipur()
    data["fees"][1]["osm_ids"] = data["fees"][0]["osm_ids"]
    with pytest.raises(DatasetError, match="more than one fee"):
        load_dataset(write(tmp_path, data))


def test_the_slug_must_match_the_file_name(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="must match the file name"):
        load_dataset(write(tmp_path, jaipur(), name="jaipur-old"))


def test_the_currency_must_be_a_trip_currency(tmp_path: Path) -> None:
    data = jaipur()
    data["currency"] = "BGN"
    with pytest.raises(DatasetError, match="not a supported trip currency"):
        load_dataset(write(tmp_path, data))


def test_missing_values_are_listed() -> None:
    missing = missing_values(load_dataset(DATA_DIR / "jaipur.yaml"))
    assert "City Palace foreign fee (no_public_source)" in missing
    assert "breakfast budget (no_public_source)" in missing


# --- tier and seeding ---


def test_only_a_passed_audit_makes_a_destination_curated(tmp_path: Path) -> None:
    data = jaipur()
    for status in ("pending", "failed"):
        data["audit"]["status"] = status
        assert load_dataset(write(tmp_path, data)).tier == "map_only"
    data["audit"]["status"] = "passed"
    assert load_dataset(write(tmp_path, data)).tier == "curated"


def test_the_seeded_document_keeps_exact_amounts_and_the_tier() -> None:
    doc = document(load_dataset(DATA_DIR / "kolkata.yaml"), NOW)
    assert doc["slug"] == "kolkata"
    assert doc["centre"] == {"lat": 22.5726, "lon": 88.3639}
    assert doc["tier"] == "curated"  # its audit passed (data/destinations/kolkata.yaml)
    assert doc["stay"]["budget"]["per_room_night"]["typical"] == "2750.5"  # a string, never a float
    assert doc["seeded_at"] == NOW


def test_the_shared_defaults_are_seeded_as_one_reserved_document() -> None:
    defaults = load_defaults()
    doc = defaults_document(defaults, NOW)
    assert (doc["slug"], doc["kind"], doc["seeded_at"]) == ("_defaults", "defaults", NOW)
    assert doc["durations"]["minutes"]["fort"] == 150
    stored = {k: v for k, v in doc.items() if k not in ("slug", "kind", "seeded_at")}
    assert Defaults.model_validate(stored) == defaults


# --- the audit ---


def osm(n: int, name: str, kind: str = "museum", **tags: str) -> Place:
    source = SourceRef(type="osm", name="OpenStreetMap", status="verified")
    return Place(
        id=f"osm:node/{n}",
        name=name,
        category="food" if kind == "restaurant" else "attraction",
        kind=kind,
        lat=26.9,
        lon=75.8,
        tags=tags,
        source=source,
    )


def places(sights: int, food: int, *extra: Place) -> PlacesResult:
    found = [osm(i, f"Sight {i}", wikidata="Q1") for i in range(sights)]
    found += [osm(1000 + i, f"Food {i}", "restaurant") for i in range(food)]
    found += extra
    return PlacesResult(
        lat=26.9,
        lon=75.8,
        radius_m=10_000,
        places=found,
        counts={"attraction": sights + len(extra), "food": food, "stay": 0},
        retrieved_at=NOW,
    )


def matrix(approximate: bool = False) -> Matrix:
    return Matrix(
        points=[Point(lat=26.9, lon=75.8), Point(lat=26.92, lon=75.82)],
        distance_m=[[0, 5000], [5000, 0]],
        duration_s=[[0, 600], [600, 0]],
        approximate=approximate,
        source=SourceRef(type="api_live", name="OSRM", status="verified"),
    )


def rate() -> FxRate:
    source = SourceRef(type="api_live", name="Frankfurter", status="verified")
    return FxRate(
        base="INR", quote="USD", rate=Decimal("0.0108"), rate_date=date(2026, 12, 16), source=source
    )


def run(**overrides: Any) -> Any:
    ds: Dataset = load_dataset(DATA_DIR / "jaipur.yaml")
    hawa = osm(542886858, "Hawa Mahal", "monument")
    args: dict[str, Any] = {
        "places": places(20, 20, hawa),
        "matrix": matrix(),
        "route_labels": ["Centre", "Hawa Mahal"],
        "fx": rate(),
        "run_at": NOW,
    }
    return audit(ds, **{**args, **overrides})


def test_a_well_covered_destination_passes() -> None:
    result = run()
    assert result.passed
    assert result.map_tier == "map_only"
    assert result.wikidata_share == pytest.approx(20 / 21)
    assert result.fees_matched == ["Hawa Mahal"]
    assert "Amber Fort" in result.fees_unmatched
    fees = next(c for c in result.checks if c.name == "Fees on the map")
    assert not fees.passed and not fees.blocking  # a warning, not a failure


def test_too_few_places_fails() -> None:
    result = run(places=places(14, 40))
    assert not result.passed
    assert result.map_tier == "insufficient"


def test_unreadable_map_data_fails() -> None:
    result = run(places=Unavailable("overpass", "places_unavailable", "overpass answered 504."))
    assert not result.passed
    assert result.map_tier is None


def test_straight_line_routes_fail() -> None:
    assert not run(matrix=matrix(approximate=True)).passed


def test_an_unsupported_currency_fails() -> None:
    assert not run(
        fx=Unavailable("frankfurter", "currency_unsupported", "INR is not supported.")
    ).passed


def test_the_report_names_the_result_and_its_evidence() -> None:
    text = render(run())
    assert text.startswith("# Coverage audit: Jaipur\n")
    assert "- Result: **PASSED**" in text
    assert "| Fees on the map | warning |" in text
    assert "© OpenStreetMap contributors (ODbL)" in text
    assert "- Centre → Hawa Mahal: 5.0 km, 10 min by car" in text
    assert "- City Palace foreign fee (no_public_source)" in text
