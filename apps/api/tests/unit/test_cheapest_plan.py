"""T-106, PREF-03: the cheapest plan a curated destination allows, and each budget band
as an amount, which the trip form suggests. The same rule sets the evaluation's budgets."""

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import get_clock
from app.core.config import Settings, get_app_settings
from app.evaluation.cases import MULTIPLIER
from app.modules.auth.tokens import create_access_token
from app.modules.destinations.dataset import DATA_DIR, Dataset, load_dataset
from app.modules.destinations.repository import get_destination_repo
from app.planning.minimum_cost import BAND_MULTIPLE, band_amount, minimum_cost

SETTINGS = Settings(app_env="test", jwt_secret=SecretStr("c" * 64))
NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
URL = "/api/v1/destinations/cheapest-plan"
KOLKATA = load_dataset(DATA_DIR / "kolkata.yaml")
JAIPUR = load_dataset(DATA_DIR / "jaipur.yaml")


class FakeDatasets:
    async def dataset(self, slug: str) -> Dataset | None:
        return {"kolkata": KOLKATA, "jaipur": JAIPUR}.get(slug)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_destination_repo] = lambda: FakeDatasets()
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    return TestClient(app)


def auth() -> dict[str, str]:
    token = create_access_token(user_id="u1", role="user", settings=SETTINGS, now=datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


def query(**over: str | int) -> dict[str, str | int]:
    return {"slug": "kolkata", "days": 3, "travellers": 2, "stay_tier": "mid_range", **over}


def test_it_is_the_evaluations_minimum_with_its_sources(client: TestClient) -> None:
    response = client.get(URL, params=query(), headers=auth())

    assert response.status_code == 200
    body = response.json()
    expected = minimum_cost(KOLKATA, days=3, travellers=2, tier="mid_range")
    assert expected is not None and expected > 0
    assert body["amount_minor"]["value"] == expected
    assert body["currency"] == KOLKATA.currency
    source = body["amount_minor"]["source"]
    assert (source["type"], source["status"]) == ("derived", "estimated")
    assert source["inputs"][0]["type"] == "cost_index"
    assert source["inputs"][0]["reviewed_at"] == KOLKATA.reviewed_at.isoformat()


def test_a_tier_with_no_price_is_unavailable_not_zero(client: TestClient) -> None:
    assert minimum_cost(JAIPUR, days=3, travellers=2, tier="premium") is None
    body = client.get(URL, params=query(slug="jaipur", stay_tier="premium"), headers=auth()).json()

    assert body["amount_minor"]["value"] is None
    assert body["amount_minor"]["source"]["status"] == "unavailable"
    assert body["amount_minor"]["source"]["reason"] == "no_stay_or_meal_price"
    for band in ("tight", "moderate", "generous"):
        assert body["by_band"][band]["value"] is None
        assert body["by_band"][band]["source"]["reason"] == "no_stay_or_meal_price"


def test_each_band_is_its_multiple_rounded_up_to_a_whole_unit(client: TestClient) -> None:
    body = client.get(URL, params=query(), headers=auth()).json()
    minimum = body["amount_minor"]["value"]

    for band, multiple in (("tight", 1.05), ("moderate", 1.3), ("generous", 2)):
        fact = body["by_band"][band]
        assert fact["value"] % 100 == 0  # whole rupees
        assert minimum * multiple <= fact["value"] < minimum * multiple + 100
        assert (fact["source"]["type"], fact["source"]["status"]) == ("derived", "estimated")
        assert fact["source"]["inputs"][0] == body["amount_minor"]["source"]


def test_band_amounts_round_up_and_respect_currencies_without_minor_units() -> None:
    assert band_amount(1_000_000, "tight", "INR") == 1_050_000
    assert band_amount(1_000_050, "moderate", "INR") == 1_300_100  # 1,300,065 → ₹13,001
    assert band_amount(10_001, "moderate", "JPY") == 13_002  # ¥13,001.3 → ¥13,002


def test_the_form_and_the_evaluation_share_the_bands() -> None:
    assert all(MULTIPLIER[band] == multiple for band, multiple in BAND_MULTIPLE.items())


def test_a_place_without_curated_data_is_404(client: TestClient) -> None:
    response = client.get(URL, params=query(slug="lisbon"), headers=auth())
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "destination_not_found"


@pytest.mark.parametrize(
    "bad", [{"days": 0}, {"days": 15}, {"travellers": 11}, {"stay_tier": "palace"}, {"slug": "A/B"}]
)
def test_out_of_range_questions_are_422(client: TestClient, bad: dict[str, str | int]) -> None:
    assert client.get(URL, params=query(**bad), headers=auth()).status_code == 422
