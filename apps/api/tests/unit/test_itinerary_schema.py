"""T-112: the itinerary schema and the provenance rules (DATA-09, ITIN-11).

Done when: fixtures are valid; `llm_estimate` and a reason-less `unavailable` are rejected.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.provenance import Fact, Prose, Sourced, SourceRef, unavailable
from app.modules.itinerary.schemas import ItineraryVersion

# Golden fixtures, shared with the web app (T-127).
FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


@pytest.fixture
def proposed() -> dict[str, Any]:
    return load("jaipur_proposed.json")


def first_slot(doc: dict[str, Any]) -> dict[str, Any]:
    slot: dict[str, Any] = doc["days"][0]["slots"][0]
    return slot


def rejected(doc: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ItineraryVersion.model_validate(doc)


# --- Fixtures ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["jaipur_proposed.json", "jaipur_needs_review.json"])
def test_fixtures_are_valid(name: str) -> None:
    version = ItineraryVersion.model_validate(load(name))
    assert len(version.days) == 3
    assert sum(len(d.slots) for d in version.days) == 6


@pytest.mark.parametrize("name", ["jaipur_proposed.json", "jaipur_needs_review.json"])
def test_fixture_budgets_add_up_as_the_builder_makes_them(name: str) -> None:
    """The web's Budget view shows these numbers as they are (T-129): they must be what
    app/planning/version.py would save. Two travellers and INR 50,000, as the web's
    `jaipurTrip`."""
    budget = ItineraryVersion.model_validate(load(name)).budget
    assert budget is not None
    lines = {line.category: line for line in budget.lines}
    assert list(lines) == ["stay", "food", "transport", "activities", "buffer"]
    known = [line.amount.value for line in budget.lines if line.amount.value is not None]
    for part in ("low_minor", "typical_minor", "high_minor"):
        assert getattr(budget, part) == sum(getattr(m, part) for m in known), part
        subtotal = sum(getattr(m, part) for c, m in zip(lines, known, strict=True) if c != "buffer")
        buffer = lines["buffer"].amount.value
        assert buffer is not None and getattr(buffer, part) == round(subtotal / 10), part
    assert budget.per_person_minor * 2 == budget.typical_minor
    assert budget.remaining_minor == 5_000_000 - budget.typical_minor
    assert budget.utilisation == round(budget.typical_minor / 5_000_000, 4)
    assert budget.unknown_items == sum(line.unknown_items for line in budget.lines)


def test_round_trip_keeps_every_source(proposed: dict[str, Any]) -> None:
    again = ItineraryVersion.model_validate_json(
        ItineraryVersion.model_validate(proposed).model_dump_json(by_alias=True)
    )
    assert again.days[0].slots[0].duration_min.source.type == "curated"
    assert again.days[0].slots[0].cost.source.type == "cost_index"


def test_unavailable_values_are_allowed_when_honest() -> None:
    version = ItineraryVersion.model_validate(load("jaipur_needs_review.json"))
    weather = version.days[2].weather
    assert weather.value is None
    assert weather.source.reason == "forecast_out_of_range"
    cost = version.days[0].slots[1].cost  # Johari Bazaar: no published fee
    assert cost.value is None and cost.source.reason == "no_fee_data"


# --- SourceRef rules --------------------------------------------------------------------


def test_llm_estimate_is_rejected() -> None:
    with pytest.raises(ValidationError, match="llm_estimate is not allowed"):
        SourceRef(type="llm_estimate", name="Planner", status="estimated")


def test_unavailable_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="needs a reason"):
        SourceRef(type="unavailable", name="x", status="unavailable")
    with pytest.raises(ValidationError, match="needs a reason"):
        SourceRef(type="unavailable", name="x", status="unavailable", reason="   ")


def test_unavailable_type_and_status_go_together() -> None:
    with pytest.raises(ValidationError, match="go together"):
        SourceRef(type="osm", name="x", status="unavailable", reason="timeout")
    with pytest.raises(ValidationError, match="go together"):
        SourceRef(type="unavailable", name="x", status="verified", reason="timeout")


def test_unavailable_helper_builds_a_valid_source() -> None:
    source = unavailable("Open-Meteo", "provider_timeout")
    assert source.status == "unavailable" and source.reason == "provider_timeout"


# --- {value, source} rules --------------------------------------------------------------


def test_known_value_cannot_claim_to_be_unavailable() -> None:
    with pytest.raises(ValidationError, match="must be null"):
        Sourced[int](value=5, source=unavailable("x", "no_data"))


def test_missing_value_must_be_explained() -> None:
    real = SourceRef(type="osm", name="OpenStreetMap", status="verified")
    with pytest.raises(ValidationError, match="must say why"):
        Sourced[int](value=None, source=real)


def test_a_fact_cannot_come_from_the_model() -> None:
    llm = SourceRef(type="llm_generated", name="Planner", status="estimated")
    with pytest.raises(ValidationError, match="cannot be llm_generated"):
        Fact[int](value=120, source=llm)


def test_prose_must_be_written_by_the_model_or_a_template() -> None:
    osm = SourceRef(type="osm", name="OpenStreetMap", status="verified")
    with pytest.raises(ValidationError, match="prose must be"):
        Prose(value="Lovely fort", source=osm)
    template = SourceRef(type="derived", name="Template", status="estimated")
    assert Prose(value="Fits your interest in history", source=template).value


# --- Itinerary rules --------------------------------------------------------------------


def test_llm_priced_activity_is_rejected(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["cost"]["source"] = {
        "type": "llm_estimate",
        "name": "Planner",
        "status": "estimated",
    }
    rejected(doc, "llm_estimate is not allowed")


def test_reasonless_unavailable_cost_is_rejected(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["cost"] = {
        "value": None,
        "source": {"type": "unavailable", "name": "No source", "status": "unavailable"},
    }
    rejected(doc, "needs a reason")


def test_invented_distance_is_rejected(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    leg = doc["days"][0]["slots"][1]["leg_from_previous"]
    leg["km"]["source"] = {"type": "llm_generated", "name": "Planner", "status": "estimated"}
    rejected(doc, "cannot be llm_generated")


def test_unknown_fields_are_rejected(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["popularity_score"] = 9.5
    rejected(doc, "popularity_score")


def test_price_range_must_be_ordered(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["cost"]["value"]["low_minor"] = 99999999
    rejected(doc, "low <= typical <= high")


def test_why_tag_must_be_a_known_interest(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["why"]["tag"] = "gambling"
    rejected(doc, "tag")


def test_days_must_be_numbered_and_consecutive(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    doc["days"][1]["day"] = 3
    rejected(doc, "numbered 1, 2, 3")
    doc = copy.deepcopy(proposed)
    doc["days"][2]["date"] = "2027-02-20"
    rejected(doc, "consecutive dates")


def test_activity_ids_must_be_unique(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    doc["days"][1]["slots"][0]["id"] = first_slot(doc)["id"]
    rejected(doc, "unique")


def test_bad_clock_time_and_link_are_rejected(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    first_slot(doc)["start"] = "25:99"
    rejected(doc, "start")
    doc = copy.deepcopy(proposed)
    first_slot(doc)["links"][0]["url"] = "javascript:alert(1)"
    rejected(doc, "url")


def test_status_matches_open_issues(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    doc["issues"].append({"check": "budget", "severity": "critical", "message": "Over budget."})
    rejected(doc, "blocks 'proposed'")
    doc = copy.deepcopy(proposed)
    doc["status"] = "needs_review"
    rejected(doc, "critical issue is still open")


def test_fx_must_convert_into_the_budget_currency(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    doc["fx"] = {
        "from": "SGD",
        "to": "USD",
        "rate": "74.1",
        "source": {"type": "api_live", "name": "Frankfurter", "status": "verified"},
    }
    rejected(doc, "trip currency, or the local one")
    doc["fx"]["to"] = "INR"
    assert ItineraryVersion.model_validate(doc).fx is not None
    doc["fx"]["rate"] = None
    rejected(doc, "must say why")


def test_with_no_rate_the_budget_stays_local_and_uncompared(proposed: dict[str, Any]) -> None:
    """§17 "FX unavailable": local currency, "conversion unavailable"."""
    doc = copy.deepcopy(proposed)
    doc["fx"] = {
        "from": "INR",
        "to": "USD",
        "rate": None,
        "source": {
            "type": "unavailable",
            "name": "Frankfurter",
            "status": "unavailable",
            "reason": "provider_timeout",
        },
    }
    rejected(doc, "can't be compared")
    doc["budget"]["remaining_minor"] = doc["budget"]["utilisation"] = None
    version = ItineraryVersion.model_validate(doc)
    assert version.budget is not None and version.budget.currency == "INR"
    doc["budget"]["currency"] = "USD"
    rejected(doc, "trip currency, or the local one")


def test_a_map_only_version_has_no_budget(proposed: dict[str, Any]) -> None:
    doc = copy.deepcopy(proposed)
    doc["budget"] = None
    assert ItineraryVersion.model_validate(doc).budget is None
