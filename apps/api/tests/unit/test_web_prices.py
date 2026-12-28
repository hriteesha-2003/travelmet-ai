"""ADR 0078: prices from web pages, for a destination with no price index.

What matters most: an amount counts only when the words beside it say what it is the price
of, and without prices a trip is planned as it always was.
"""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.core.config import Settings
from app.integrations.base import Unavailable, make_http_client
from app.integrations.cache import NoCache
from app.integrations.web_search import SearchResult, TavilySearch, WebPage
from app.modules.trips.options import CURRENCIES
from app.planning.budget import _transport_day
from app.planning.recost import TripFacts, recost
from app.planning.travel import Hop
from app.planning.web_prices import (
    MARKS,
    Query,
    WebPrices,
    _money_pattern,
    amount,
    currency_of,
    find_prices,
    mentions,
    read_page,
)
from tests.unit.planning_fakes import NOW, World, trip_doc
from tests.unit.test_planning_nodes import costed
from tests.unit.test_planning_save import MAP_ONLY
from tests.unit.test_planning_save import run as run_plan

AT = datetime(2026, 12, 28, tzinfo=UTC)
HOTEL = "https://www.hotels.example/darjeeling"
GUIDE = "https://guide.example/costs"
D = Decimal


class FakeSearch:
    """Answers by a word in the query; anything else finds no pages."""

    def __init__(self, **pages: list[tuple[str, str]] | Unavailable) -> None:
        self.pages = pages
        self.queries: list[str] = []

    async def search(self, query: str) -> SearchResult | Unavailable:
        self.queries.append(query)
        found = next((p for word, p in self.pages.items() if word in query), [])
        if isinstance(found, Unavailable):
            return found
        pages = [WebPage(url=url, title="", text=text) for url, text in found]
        return SearchResult(pages=pages, retrieved_at=AT)


FULL = {
    "hotel": [(HOTEL, "4 star rooms cost Rs. 4,000 - Rs. 6,000 a night"),
              (GUIDE, "A 4 star hotel is about ₹5,000 per night")],
    "meal": [(GUIDE, "Mid-range restaurants charge ₹500 to ₹1,000 per person")],
    "taxi": [(GUIDE, "A small car for a full day costs Rs 2,500")],
}  # fmt: skip


def find(search: FakeSearch, sights: list[tuple[str, str]] | None = None) -> WebPrices | None:
    return asyncio.run(
        find_prices(
            search,
            destination="Darjeeling",
            country="India",
            country_code="IN",
            stay_tier="mid_range",
            sights=sights or [],
        )
    )


# --- Reading amounts ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [("4,000", D(4000)), ("1,20,000", D(120000)), ("1.200,50", D("1200.50")),
     ("12,50", D("12.50")), ("99.5", D("99.5")), ("1.2.3", None), ("1,2,3", None)],
)  # fmt: skip
def test_amounts_as_pages_write_them(text: str, value: Decimal | None) -> None:
    assert amount(text) == value


@pytest.mark.parametrize(
    ("text", "currency", "found"),
    [
        ("Rs. 4,000 - Rs. 6,000 for 2 nights", "INR", {4000, 6000}),
        ("₹200–500 per head, open 24 hours", "INR", {200, 500}),  # noqa: RUF001
        ("1,500 to 2,000 INR", "INR", {1500, 2000}),
        ("ab 12,50 € pro Person, 3 Gänge", "EUR", {D("12.5")}),
        ("S$15 at the hawker centre", "SGD", {15}),
        ("US$40 or S$55", "USD", {40}),
        ("built in 1880, 2 km away", "INR", set()),
        ("R150 for adults, 20 stairs", "ZAR", {150}),
    ],
)
def test_only_money_in_the_currency_counts(text: str, currency: Any, found: set[Any]) -> None:
    amounts = {x for m in mentions(text, currency) for x in (m.low, m.high)}
    assert amounts == {D(x) for x in found}


def test_every_currency_has_its_marks() -> None:
    assert set(MARKS) == CURRENCIES
    for currency in MARKS:
        _money_pattern(currency)  # type: ignore[arg-type]
        (only,) = mentions(f"{currency} 120", currency)  # type: ignore[arg-type]
        assert only.low == only.high == 120
    assert currency_of("in") == "INR"
    assert currency_of("NP") == "USD"  # no published rate for the rupee of Nepal


# --- Which price it is: lines from real pages about Darjeeling ------------------------------


def read(
    topic: Any, text: str, tier: Any = "mid_range", title: str = ""
) -> dict[str, tuple[int, int]]:
    sight = ("osm:way/1", "Himalayan Zoological Park") if topic == "fee" else None
    page = WebPage(url=GUIDE, title=title or (sight[1] if sight else ""), text=text)
    prices = read_page(page, Query(topic, "", sight), "INR", tier)
    return {p.item: (int(p.low), int(p.high)) for p in prices}


@pytest.mark.parametrize(
    ("topic", "text", "found"),
    [
        ("stay", "3 Star: Rs. 4,000 - Rs. 6,000; 4 Star: Rs. 6,000 - Rs. 9,000; 5 Star: "
                 "Rs. 9,000 upwards", {"room": (6000, 9000)}),
        ("stay", "| 4-star / boutique | ₹6,000 – ₹12,000 | Mountain-view rooms |",  # noqa: RUF001
         {"room": (6000, 12000)}),
        ("stay", "- Price per night: INR 12000 onwards", {}),
        ("stay", "4 star hotels, price starting from ₹879", {}),
        ("stay", "The average hotel is ₹3,000 per night", {}),  # which class?
        ("meal", "Mid-range restaurants typically charge between ₹500-₹1000 per person for a meal.",
         {"meal": (500, 1000)}),
        ("meal", "A meal at a budget restaurant can cost between ₹100-₹300 per person.", {}),
        ("meal", "- Mid-range Hotels: ₹1,500-₹3,000 per night for better amenities.", {}),
        ("transport", "A local sightseeing car in Darjeeling usually costs between ₹1,400 and "
                      "₹3,500 for one day.", {"day": (1400, 3500)}),
        ("transport", "| Local Sightseeing (8 hrs) | Sedan / SUV | ₹2,500 – ₹3,200 |",  # noqa: RUF001
         {"day": (2500, 3200)}),
        ("transport", "Darjeeling taxi fares start at ₹3,300 per car, one way, before 5% GST.", {}),
        ("transport", "| Darjeeling to Gangtok | Rs. 4,000 | Rs. 5,000 |", {}),
        ("transport", "The fare is ₹18 per km after that", {"km": (18, 18)}),
        ("transport", "The base fare is ₹50 plus ₹18 per km", {"base": (50, 50), "km": (18, 18)}),
        ("transport", "Taxis charge ₹100 for the first 2 km and then ₹25 per km",
         {"base": (100, 100), "km": (25, 25)}),
        ("transport", "The minimum fare for airport drop off is Rs.1400", {}),
        ("transport", "Day tours start at ₹3,500 per day", {}),
        ("meal", "Mid-range dinners cost from ₹500 ($6) to ₹900 ($11) per person",
         {"meal": (500, 900)}),
        ("fee", "the entry fee is INR 110 for adults and INR 180 for foreign visitors.",
         {"entry": (110, 110), "foreign": (180, 180)}),
        ("fee", "Entry: Indians ₹110, foreigners ₹180", {"entry": (110, 110),
                                                        "foreign": (180, 180)}),
        ("fee", "Entry Fee: INR 30 (adults), INR 10 (children)", {"entry": (30, 30)}),
        ("fee", "Camera fee Rs. 10", {}),
        ("fee", "₹16,500/person", {}),
    ],
)  # fmt: skip
def test_a_price_counts_only_if_its_words_say_so(
    topic: Any, text: str, found: dict[str, Any]
) -> None:
    assert read(topic, text) == found


def test_a_page_about_another_sight_is_not_read() -> None:
    page = WebPage(url=GUIDE, title="Rock Garden", text="Entry fee: ₹20")
    query = Query("fee", "", ("osm:way/1", "Himalayan Zoological Park"))
    assert read_page(page, query, "INR", "budget") == []


def test_prices_combine_across_pages_with_their_addresses() -> None:
    found = find(FakeSearch(**FULL))
    assert found is not None
    stay = found.rates.stay_per_room_night
    assert stay.value is not None
    assert (stay.value.low_minor, stay.value.typical_minor, stay.value.high_minor) == (
        400_000, 500_000, 600_000,
    )  # fmt: skip
    assert stay.source.type == "web" and stay.source.status == "estimated"
    assert stay.source.confidence == "medium"
    assert [p.url for p in stay.source.inputs] == [HOTEL, GUIDE]
    assert found.rates.meals["lunch"].source.confidence == "low"  # one page
    assert found.rates.meals["breakfast"].value is None  # nobody asked for one
    assert found.rates.taxi_per_km.value is None


def test_a_price_far_from_the_others_is_left_out() -> None:
    pages = [
        (f"https://s{i}.example/", f"4 star rooms at ₹{p} a night")
        for i, p in enumerate(["4,000", "5,000", "90,000"])
    ]
    found = find(FakeSearch(hotel=pages))
    assert found is not None and found.rates.stay_per_room_night.value is not None
    assert found.rates.stay_per_room_night.value.high_minor == 500_000


def test_fees_belong_to_their_own_sight() -> None:
    sights = [("osm:way/1", "Zoo"), ("osm:way/2", "Museum")]
    search = FakeSearch(Zoo=[(GUIDE, "Zoo tickets: Indians ₹110, foreigners ₹180")])
    found = find(search, sights)
    assert found is not None and set(found.fees) == {"osm:way/1"}
    domestic, foreign = found.fees["osm:way/1"]
    assert domestic.value is not None and domestic.value.typical_minor == 11_000
    assert foreign.value is not None and foreign.value.typical_minor == 18_000


def test_no_pages_means_no_prices() -> None:
    down = Unavailable("tavily", "provider_error", "432")
    assert find(FakeSearch(hotel=down, meal=down, taxi=down)) is None


# --- In a plan ----------------------------------------------------------------------------


def web_world(search: FakeSearch | None = None, **trip: Any) -> World:
    world = World(trip=trip_doc(destination={**MAP_ONLY}, **trip))
    world.web_search = search or FakeSearch(**FULL)
    return world


def test_a_map_only_trip_gets_a_budget_from_the_web() -> None:
    world = web_world()
    run_plan(world)
    version = world.versions.only()
    assert version.budget is not None and version.web_rates is not None
    by = {line.category: line for line in version.budget.lines}
    assert by["stay"].amount.value is not None
    assert by["stay"].amount.value.typical_minor == 500_000 * 3  # 3 days, 2 people, 1 room
    assert [s.type for s in by["stay"].amount.source.inputs] == ["web"]
    assert by["food"].amount.value is not None
    assert by["food"].amount.value.typical_minor == 75_000 * 2 * 2 * 3  # 2 meals, 2 people
    assert by["food"].unknown_items == 1  # breakfast


def test_an_edit_recalculates_from_the_same_web_prices() -> None:
    world = web_world()
    run_plan(world)
    version = world.versions.only()
    again = recost(version, TripFacts.of(world.trip), None, NOW)
    assert again.model_dump() == version.budget.model_dump()  # type: ignore[union-attr]


def test_a_days_car_hire_is_counted_once_a_day() -> None:
    costs = costed(web_world())["costs"]
    assert costs.taxi.value is None

    class Rides:
        def hops(self, _route: list[str]) -> list[Hop]:
            ride = Hop(distance_m=4000, minutes=10, mode="taxi", approximate=False, source=None)
            return [ride, ride, ride]

    line = _transport_day([], costs, 5, Rides())  # type: ignore[arg-type]
    assert line.amount.typical == 250_000 * 2  # 5 people need two cars, once each
    assert (line.priced, line.unknown) == (3, 0)


def test_a_fare_per_km_needs_its_starting_fare() -> None:
    per_km = {**FULL, "taxi": [(GUIDE, "Taxis charge ₹18 per km")]}
    assert costed(web_world(FakeSearch(**per_km)))["costs"].taxi.value is None
    both = {**FULL, "taxi": [(GUIDE, "The base fare is ₹50 plus ₹18 per km")]}
    fare = costed(web_world(FakeSearch(**both)))["costs"].taxi.value
    assert fare is not None
    assert (fare.base.typical_minor, fare.per_km.typical_minor) == (5_000, 1_800)


def test_the_travellers_own_figures_come_first() -> None:
    world = web_world(cost_assumptions={"stay_per_night_minor": 300_000})
    run_plan(world)
    assert world.web_search.queries == []
    assert world.versions.only().web_rates is None


def test_a_curated_trip_never_searches() -> None:
    world = World(web_search=FakeSearch(**FULL))
    run_plan(world)
    assert world.web_search.queries == []


def test_with_the_search_down_the_plan_has_no_prices_as_before() -> None:
    down = Unavailable("tavily", "provider_error", "432")
    world = web_world(FakeSearch(hotel=down, meal=down, taxi=down))
    run_plan(world)
    version = world.versions.only()
    assert version.budget is None and version.web_rates is None


def test_searches_name_the_place_and_nothing_about_the_traveller() -> None:
    world = web_world(notes="My name is Asha and I use a wheelchair")
    run_plan(world)
    assert world.web_search.queries
    for query in world.web_search.queries:
        assert "Udaipur" in query
        assert "Asha" not in query and "wheelchair" not in query


# --- Tavily -------------------------------------------------------------------------------

KEY = "tvly-test-key"


def tavily() -> TavilySearch:
    settings = Settings(app_env="test", adapter_backoff_s=0, adapter_retries=0)
    client = make_http_client(settings)
    return TavilySearch(client=client, cache=NoCache(), settings=settings, api_key=SecretStr(KEY))


@respx.mock
def test_tavily_pages() -> None:
    route = respx.post("https://api.tavily.com/search").respond(
        json={"results": [{"url": GUIDE, "title": "Costs", "content": "₹500", "score": 1},
                          {"url": "javascript:alert(1)", "content": "₹1"}]}
    )  # fmt: skip
    found = asyncio.run(tavily().search("Darjeeling hotels"))
    assert isinstance(found, SearchResult)
    assert [p.url for p in found.pages] == [GUIDE]
    request = route.calls.last.request
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in request.content.decode()


@respx.mock
@pytest.mark.parametrize("status", [401, 432, 500])
def test_tavily_failures_are_unavailable(status: int, caplog: pytest.LogCaptureFixture) -> None:
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(status))
    assert isinstance(asyncio.run(tavily().search("x")), Unavailable)
    assert KEY not in caplog.text
