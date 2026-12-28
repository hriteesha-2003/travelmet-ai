"""Prices from the web for a destination with no price index (ADR 0078). No LLM.

1. **Search**: a few fixed queries (stay, meals, getting around, the entry fee of the
   best-placed sights that usually charge one).
2. **Read**, by rule: every amount in the destination's currency, with the words right
   around it. It counts only if those words say it is the price asked for: a night in the
   trip's hotel class, a meal in its restaurant class, "per km", a full day's car, an
   adult's entry. A child's ticket, a town transfer or a "from" price doesn't.
3. **Combine**: one price per site, without outliers; the lowest and highest amounts, and
   the median as the typical price. Every price keeps its pages' addresses.

A small model was tried for step 2 and mislabelled most lines (a transfer as a fare per
km, a hotel room as a meal), so the rules decide, and prefer no price to a doubtful one.

The pages are untrusted text: whatever they say, the only thing that can come out is an
amount they contain. Nothing here fails a plan; without prices it is planned as before.
"""

import asyncio
import logging
import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol
from urllib.parse import urlsplit

from app.core.provenance import Fact, SourceRef, unavailable
from app.integrations.base import Unavailable
from app.integrations.web_search import SearchResult, WebPage
from app.modules.itinerary.schemas import Money, WebRates
from app.modules.trips.options import CURRENCIES, ZERO_DECIMAL, Currency, StayTier

logger = logging.getLogger(__name__)

WEB = "Web prices"
WEB_MEALS = f"{WEB}: meals"  # also tells a meal stop from a sight (recost.py)
NO_WEB_PRICE = "no_web_price"
ROOM_OCCUPANCY = 2

MAX_FEES = 5  # sights whose entry fee is searched: one search each
MAX_SPREAD = 8  # a range whose high is more than this many times its low is not one price
OUTLIER = 3  # with 3+ pages, one this many times off the median is left out

# Kinds of sight (app/integrations/places.py) that usually sell tickets.
PAID_KINDS = frozenset({
    "museum", "zoo", "aquarium", "theme_park", "gallery", "fort", "castle", "palace",
    "monument", "ruins", "archaeological_site", "attraction",
})  # fmt: skip

EURO = "AT BE BG CY DE EE ES FI FR GR HR IE IT LT LU LV MC MT NL PT SI SK SM VA"
COUNTRY_CURRENCY: dict[str, Currency] = {
    **dict.fromkeys(EURO.split(), "EUR"),
    "AU": "AUD", "BR": "BRL", "CA": "CAD", "CH": "CHF", "CN": "CNY", "CZ": "CZK",
    "DK": "DKK", "GB": "GBP", "HK": "HKD", "HU": "HUF", "ID": "IDR", "IL": "ILS",
    "IN": "INR", "IS": "ISK", "JP": "JPY", "KR": "KRW", "LI": "CHF", "MX": "MXN",
    "MY": "MYR", "NO": "NOK", "NZ": "NZD", "PH": "PHP", "PL": "PLN", "RO": "RON",
    "SE": "SEK", "SG": "SGD", "TH": "THB", "TR": "TRY", "US": "USD", "ZA": "ZAR",
}  # fmt: skip
# How each currency is written on pages, beside its code.
MARKS: dict[str, str] = {
    "AUD": r"AU\$|A\$|\$", "BRL": r"R\$", "CAD": r"CA\$|C\$|\$", "CHF": r"Fr\.", "CNY": "¥|RMB",
    "CZK": "Kč", "DKK": r"kr\.?", "EUR": "€|euros?", "GBP": "£", "HKD": r"HK\$", "HUF": "Ft",
    "IDR": "Rp", "ILS": "₪|NIS", "INR": r"₹|Rs\.?|rupees", "ISK": "kr", "JPY": "¥|yen",
    "KRW": "₩|won", "MXN": r"MX\$|\$", "MYR": "RM", "NOK": "kr", "NZD": r"NZ\$|\$",
    "PHP": "₱|pesos", "PLN": "zł", "RON": "lei", "SEK": "kr", "SGD": r"S\$|\$",
    "THB": "฿|baht", "TRY": "₺|TL", "USD": r"US\$|\$|dollars", "ZAR": r"R",
}  # fmt: skip

TIER_WORDS: dict[StayTier, tuple[str, str]] = {  # (hotels, restaurants), as in §8.4
    "budget": ("budget 3 star hotel", "budget"),
    "mid_range": ("4 star hotel", "mid-range"),
    "premium": ("5 star luxury hotel", "fine dining"),
}

Topic = Literal["stay", "meal", "transport", "fee"]
Item = Literal["room", "meal", "base", "km", "day", "entry", "foreign"]


class WebSearch(Protocol):
    async def search(self, query: str) -> SearchResult | Unavailable: ...


@dataclass(frozen=True)
class Query:
    topic: Topic
    text: str
    sight: tuple[str, str] | None = None  # (place id, name), for a fee


@dataclass(frozen=True)
class Price:
    query: Query
    item: Item
    url: str
    low: Decimal
    high: Decimal

    @property
    def middle(self) -> Decimal:
        return (self.low + self.high) / 2


@dataclass(frozen=True)
class WebPrices:
    rates: WebRates
    fees: dict[str, tuple[Fact[Money], Fact[Money]]] = field(default_factory=dict)


def currency_of(country_code: str) -> Currency:
    """The country's currency, or US dollars where ours has no published rate: travel
    pages about such countries usually quote dollars too."""
    return COUNTRY_CURRENCY.get(country_code.upper(), "USD")


async def find_prices(
    search: WebSearch,
    *,
    destination: str,
    country: str | None,
    country_code: str,
    stay_tier: StayTier,
    sights: Sequence[tuple[str, str]],  # (place id, name), best first
) -> WebPrices | None:
    """The prices found, or None when there are none: search down, or nothing usable."""
    currency = currency_of(country_code)
    where = f"{destination}, {country}" if country else destination
    asked = queries(where, currency, stay_tier, sights)
    answers = await asyncio.gather(*(search.search(q.text) for q in asked))
    found = [a for a in answers if isinstance(a, SearchResult)]
    prices = [
        price
        for query, answer in zip(asked, answers, strict=True)
        if isinstance(answer, SearchResult)
        for page in answer.pages
        for price in read_page(page, query, currency, stay_tier)
    ]
    logger.info(
        "web_prices_read",
        extra={"searches": len(asked), "answered": len(found), "prices": len(prices)},
    )
    if not prices:
        return None
    return combine(prices, asked, currency, max(a.retrieved_at for a in found))


def queries(
    where: str, currency: Currency, tier: StayTier, sights: Sequence[tuple[str, str]]
) -> list[Query]:
    hotel, food = TIER_WORDS[tier]
    return [
        Query("stay", f"{where} {hotel} average price per night {currency}"),
        Query("meal", f"{where} {food} restaurant meal cost per person {currency}"),
        Query("transport", f"{where} taxi base fare and fare per km, full day car hire {currency}"),
        *(
            Query("fee", f"{name}, {where} entry fee ticket price {currency}", (place_id, name))
            for place_id, name in sights[:MAX_FEES]
        ),
    ]


# --- Read: amounts, and the words around them ---------------------------------------------

_NUMBER = r"\d[\d.,]*\d|\d"
_DASH = r"\s*(?:\([^)]{1,20}\)\s*)?(?:-|–|—|to|and)\s*"  # noqa: RUF001 (pages use every dash)


def _money_pattern(currency: Currency) -> re.Pattern[str]:
    mark = f"(?:{MARKS[currency]}|{currency})"
    # "Rs. 4,000 - Rs. 6,000", "₹200–500", "1,500 to 2,000 INR": a range's two ends count.
    return re.compile(
        rf"(?<![A-Za-z$]){mark}\s?(?P<a>{_NUMBER})(?:{_DASH}(?:{mark}\s?)?(?P<b>{_NUMBER}))?"
        rf"|(?<![\w.,])(?P<c>{_NUMBER})(?:{_DASH}(?P<d>{_NUMBER}))?\s?{mark}(?![A-Za-z])",
        re.IGNORECASE if len(MARKS[currency]) > 1 else 0,
    )


def amount(text: str) -> Decimal | None:
    """ "1,20,000", "1.200,50" and "12,50" as numbers; None for anything unclear."""
    if re.fullmatch(r"\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?", text):
        text = text.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", text):
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", text):
        text = text.replace(",", ".")
    return Decimal(text) if re.fullmatch(r"\d+(\.\d+)?", text) else None


@dataclass(frozen=True)
class Mention:
    """One amount or range on a page."""

    low: Decimal
    high: Decimal
    near: str  # the words that belong to it: since the last amount, up to the next comma
    sentence: str  # its whole sentence, list item or table row


_BREAK = re.compile(r"\n+|\[\.\.\.\]|;|•|(?<=[a-z0-9)%])[.!?]\s+(?=[A-Z*#-])")
_CUT = re.compile(r"[,;|(]|\band\b|\bwhile\b|\bbut\b")


def mentions(text: str, currency: Currency) -> list[Mention]:
    result = []
    for sentence in _BREAK.split(text):
        row = "|" in sentence  # a table row: its label is in the first cells
        end = 0
        first = row_label = ""
        found = list(_money_pattern(currency).finditer(sentence))
        for i, match in enumerate(found):
            ends = [amount(g) for g in match.groups() if g]
            before = sentence[end : match.start()]
            if i:  # "₹100 for the first 2 km and then ₹25": what the last amount was for ends
                before = _CUT.split(before)[-1]
            after = sentence[match.end() : found[i + 1].start() if i + 1 < len(found) else None]
            end = match.end()
            if row:
                row_label = first = first or before
            cut = _CUT.search(after)
            near = f"{row_label if row else before} {after[: cut.start()] if cut else after}"
            values = [e for e in ends if e is not None and e > 0]
            if not values or len(values) != len(ends) or max(values) > min(values) * MAX_SPREAD:
                continue
            result.append(Mention(min(values), max(values), near.lower(), sentence.lower()))
    return result


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![a-z])(?:{pattern})(?![a-z])")


HOTEL_CLASS: dict[StayTier, re.Pattern[str]] = {
    "budget": _words(r"3[ -]?stars?|three[ -]stars?|budget"),
    "mid_range": _words(r"4[ -]?stars?|four[ -]stars?|mid[ -]?range"),
    "premium": _words(r"5[ -]?stars?|five[ -]stars?|luxury"),
}
MEAL_CLASS: dict[StayTier, re.Pattern[str]] = {
    "budget": _words(r"budget|cheap|inexpensive|street food|local eater(?:y|ies)|casual"),
    "mid_range": _words(r"mid[ -]?range|moderate|mid[ -]?tier"),
    "premium": _words(r"fine[ -]dining|upscale|high(?:er)?[ -]end|luxury"),
}
A_ROOM = _words(r"nights?|nightly|rooms?|hotels?|stars?")
# One amount that is only a lower limit. (A range's "from ₹200 to ₹500" is a price.)
LOWER_LIMIT = _words(
    r"from|starts?|starting|onwards?|upwards?|lowest|cheapest|as low as|under|over|more than"
)
NOT_A_ROOM = _words(
    r"packages?|trips?|tours?|"
    r"per person|dorms?|beds?|hostels?|taxi|meals?|save|off"
)
A_MEAL = _words(r"meals?|per (?:person|head)|restaurants?|lunch|dinner|dining")
NOT_A_MEAL = _words(
    r"nights?|rooms?|hotels?|stay|breakfast|coffee|drinks?|beers?|dish(?:es)?|servings?|plates?|"
    r"snacks?|for two|couple|per day|a day|daily|trips?|packages?|tours?"
)
PER_KM = re.compile(r"(?:/|per|every|each|an?|additional)\s*(?:km|kilomet(?:er|re))(?![a-z])")
A_BASE = _words(
    r"base (?:fare|charge|rate|price)|starting (?:fare|charge|rate|price)|start (?:fare|price)|"
    r"flag[ -]?(?:fall|down|drop)(?: fare| rate)?|initial (?:fare|charge)|minimum fare|"
    r"(?:the )?first \d[\d.]* ?(?:km|kilomet(?:er|re)s?)"
)
PER_DAY = _words(r"per day|one day|a day|full[ -]day|day hire|8 ?(?:hrs?|hours?)")
PER_DAY_SLASH = re.compile(r"/\s*day(?![a-z])")
A_TRANSFER = _words(r"one[ -]way|transfers?|airport|drop|bus")
NOT_A_CAR_DAY = _words(
    r"one[ -]way|transfers?|airport|drop|bikes?|scooters?|scooty|motorcycles?|cycles?|bus|"
    r"per person|packages?|hotels?|meals?|extra|allowance|minimum"
)
AN_ENTRY = _words(r"entry|entrance|tickets?|admission|fees?|adults?")
NOT_AN_ENTRY = _words(
    r"child(?:ren)?|kids?|students?|seniors?|cameras?|video(?:graphy)?|parking|guides?|"
    r"packages?|tours?|nights?|rides?|safaris?|taxi|combo|hotels?|infants?"
)
FOREIGN = _words(r"foreign(?:ers?)?|international|overseas|non[ -][a-z]+s?")


def _in_class[T: StayTier](
    classes: dict[T, re.Pattern[str]], tier: T, mention: Mention, title: str
) -> bool:
    """Whether the closest words that name a class name this one, and no other."""
    for words in (mention.near, mention.sentence, title.lower()):
        named = {t for t, pattern in classes.items() if pattern.search(words)}
        if named:
            return named == {tier}
    return False


def _item(mention: Mention, query: Query, title: str, tier: StayTier) -> Item | None:
    """Which price this is, or None: only what its words clearly say."""
    near, sentence = mention.near, mention.sentence
    if query.topic == "transport" and PER_KM.search(near) and not A_BASE.search(near):
        return "km"
    if mention.low == mention.high and LOWER_LIMIT.search(near) and not A_BASE.search(near):
        return None
    if query.topic == "stay":
        ok = A_ROOM.search(sentence) and not NOT_A_ROOM.search(near)
        return "room" if ok and _in_class(HOTEL_CLASS, tier, mention, title) else None
    if query.topic == "meal":
        ok = A_MEAL.search(sentence) and not NOT_A_MEAL.search(near)
        return "meal" if ok and _in_class(MEAL_CLASS, tier, mention, title) else None
    if query.topic == "transport":
        if A_BASE.search(near):
            return None if A_TRANSFER.search(near) else "base"
        a_day = PER_DAY.search(near) or PER_DAY_SLASH.search(near)
        return "day" if a_day and not NOT_A_CAR_DAY.search(near) else None
    if not AN_ENTRY.search(sentence) or NOT_AN_ENTRY.search(near):
        return None
    return "foreign" if FOREIGN.search(near) else "entry"


def _names(text: str, name: str) -> bool:
    """Whether the text names the sight: at least half of its longer words."""
    words = [w for w in re.findall(r"\w+", name.lower()) if len(w) > 3] or [name.lower()]
    return sum(w in text for w in words) * 2 >= len(words)


def read_page(page: WebPage, query: Query, currency: Currency, tier: StayTier) -> list[Price]:
    """The page's prices, at most one of each kind: the first the rules accept."""
    found = mentions(page.text, currency)
    if query.sight:
        name = query.sight[1]
        if not _names(f"{page.title} {page.text}".lower(), name):
            return []
        # A page may list several sights: one that names this sight beside a price wins.
        found.sort(key=lambda m: not _names(m.near, name))
    prices: dict[str, Price] = {}
    for mention in found:
        item = _item(mention, query, page.title, tier)
        if item is not None:
            prices.setdefault(item, Price(query, item, page.url, mention.low, mention.high))
    return list(prices.values())


# --- Combine ------------------------------------------------------------------------------


def _site(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def _agreed(prices: Sequence[Price]) -> list[Price]:
    """One price per site, without the ones far from the rest when there are 3 or more."""
    first: dict[str, Price] = {}
    for price in prices:
        first.setdefault(_site(price.url), price)
    result = list(first.values())
    if len(result) >= 3:
        middle = statistics.median(p.middle for p in result)
        result = [p for p in result if middle / OUTLIER <= p.middle <= middle * OUTLIER]
    return result


def _fact(
    prices: Sequence[Price], name: str, currency: Currency, retrieved_at: datetime
) -> Fact[Money]:
    agreed = _agreed(prices)
    if not agreed:
        return Fact[Money](value=None, source=unavailable(name, NO_WEB_PRICE))
    pages = [
        SourceRef(type="web", name=_site(p.url), url=p.url, retrieved_at=retrieved_at,
                  status="estimated")
        for p in agreed
    ]  # fmt: skip
    return Fact[Money](
        value=Money(
            low_minor=_minor(min(p.low for p in agreed), currency),
            typical_minor=_minor(statistics.median(p.middle for p in agreed), currency),
            high_minor=_minor(max(p.high for p in agreed), currency),
            currency=currency,
        ),
        source=SourceRef(
            type="web",
            name=name,
            url=pages[0].url,
            retrieved_at=retrieved_at,
            status="estimated",
            confidence="medium" if len(agreed) > 1 else "low",
            inputs=pages,
        ),
    )


def _minor(value: Decimal, currency: Currency) -> int:
    return round(value * (1 if currency in ZERO_DECIMAL else 100))


def combine(
    prices: Sequence[Price], asked: Sequence[Query], currency: Currency, retrieved_at: datetime
) -> WebPrices:
    def fact(item: Item, name: str, place_id: str | None = None) -> Fact[Money]:
        mine = [
            p for p in prices
            if p.item == item and (p.query.sight or (None,))[0] == place_id
        ]  # fmt: skip
        return _fact(mine, name, currency, retrieved_at)

    meal = fact("meal", WEB_MEALS)
    # A breakfast is not a lunch: no page is asked for one, so it stays unknown.
    no_breakfast = Fact[Money](value=None, source=unavailable(WEB_MEALS, NO_WEB_PRICE))
    rates = WebRates(
        currency=currency,
        stay_per_room_night=fact("room", f"{WEB}: hotels"),
        room_occupancy=ROOM_OCCUPANCY,
        meals={"breakfast": no_breakfast, "lunch": meal, "dinner": meal},
        taxi_base=fact("base", f"{WEB}: taxi starting fare"),
        taxi_per_km=fact("km", f"{WEB}: taxi per km"),
        taxi_per_day=fact("day", f"{WEB}: car hire per day"),
    )
    fees = {}
    for sight in (q.sight for q in asked if q.sight):
        place_id, name = sight
        label = f"{WEB}: {name} entry"
        pair = fact("entry", label, place_id), fact("foreign", label, place_id)
        if any(f.value is not None for f in pair):
            fees[place_id] = pair
    return WebPrices(rates=rates, fees=fees)


assert set(MARKS) == CURRENCIES
