"""What the traveller's ratings say about kinds of place (PERS-02, T-307).

A signal is learned only when ratings agree: at least SIGNAL_MIN_PLACES different
places of one kind rated the same way, and none of that kind rated the other way.
One rating changes nothing. Each place counts once, by its newest rating, so rating
the same fort in two versions of a plan is still one fort.

Only ratings about the place itself count. A thumbs down for "too far", "too
expensive" or "wrong information", or a thumbs up for "good value", is about the
distance, the price or our data, not about liking forts.

Signals feed research scoring (app/planning/nodes/research.py): a kind the traveller
liked scores a little higher, one they didn't a little lower. Nothing is left out.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

SIGNAL_MIN_PLACES = 2
# Reasons that say something other than whether the traveller likes this kind of place.
NOT_ABOUT_THE_KIND = frozenset({"too_expensive", "good_value", "too_far", "wrong_information"})

Direction = Literal["more", "less"]


class Signal(BaseModel):
    """One kind of place the ratings agree on (or not yet)."""

    kind: str  # museum, fort, restaurant… (app/integrations/places.py)
    direction: Direction | None  # None: not learned (one place so far, or ratings disagree)
    up: list[str]  # the places rated up, newest first, by name
    down: list[str]


class Signals(BaseModel):
    kinds: list[Signal]

    def read(self) -> "SignalsRead":
        return SignalsRead(
            learned=[s for s in self.kinds if s.direction is not None],
            forming=[s for s in self.kinds if s.direction is None],
            min_places=SIGNAL_MIN_PLACES,
        )

    @property
    def more_of(self) -> list[str]:
        return sorted(s.kind for s in self.kinds if s.direction == "more")

    @property
    def less_of(self) -> list[str]:
        return sorted(s.kind for s in self.kinds if s.direction == "less")


def _counts(rating: dict[str, Any]) -> bool:
    place = rating.get("place") or {}
    return (
        rating.get("target", {}).get("type") == "activity"
        and bool(place.get("kind"))
        and bool(place.get("id"))
        and rating.get("reason") not in NOT_ABOUT_THE_KIND
    )


def signals_from(ratings: list[dict[str, Any]]) -> Signals:
    """The signals in a user's stop ratings (any order)."""
    newest: dict[str, dict[str, Any]] = {}  # by place id: its newest rating that counts
    for rating in ratings:
        if not _counts(rating):
            continue
        place_id = rating["place"]["id"]
        known = newest.get(place_id)
        if known is None or _at(rating) > _at(known):
            newest[place_id] = rating
    by_kind: dict[str, dict[str, list[tuple[datetime, str]]]] = {}
    for rating in newest.values():
        place = rating["place"]
        votes = by_kind.setdefault(place["kind"], {"up": [], "down": []})
        votes[rating["rating"]].append((_at(rating), place.get("name") or "A place"))
    kinds = []
    for kind, votes in sorted(by_kind.items()):
        up = [name for _, name in sorted(votes["up"], reverse=True)]
        down = [name for _, name in sorted(votes["down"], reverse=True)]
        direction: Direction | None = None
        if len(up) >= SIGNAL_MIN_PLACES and not down:
            direction = "more"
        elif len(down) >= SIGNAL_MIN_PLACES and not up:
            direction = "less"
        kinds.append(Signal(kind=kind, direction=direction, up=up, down=down))
    return Signals(kinds=kinds)


def _at(rating: dict[str, Any]) -> datetime:
    at: datetime = rating["updated_at"]
    return at


class SignalsRead(BaseModel):
    """`GET /users/me/signals` (PERS-03): what new plans use, and what they don't yet."""

    learned: list[Signal]  # applied to new plans
    forming: list[Signal]  # one place so far, or ratings that disagree: not applied
    min_places: int  # places of a kind that must agree before it is learned
