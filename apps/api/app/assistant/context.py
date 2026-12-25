"""What the assistant sees for one question (ASST-01, T-302): the trip, its current
version, the traveller's saved preferences and the conversation so far.

Read only. The trip and version are the owner's (every lookup names the user).
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

from pydantic import ValidationError

from app.core.db import Document
from app.modules.itinerary.schemas import ItineraryVersion
from app.modules.trips.schemas import Trip
from app.modules.trips.service import to_trip
from app.modules.users.schemas import Preferences


@dataclass(frozen=True)
class Said:
    """One earlier message, as the model may see it."""

    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class AssistantContext:
    trip: Trip
    version: ItineraryVersion | None  # the trip's current version; None before a plan
    version_id: str | None
    preferences: Preferences | None  # None: nothing saved
    history: tuple[Said, ...]  # oldest first, without the question
    question: str


class Trips(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


class Versions(Protocol):
    async def get(self, *, user_id: str, version_id: str) -> Document | None: ...


class SavedPreferences(Protocol):
    async def get(self, *, user_id: str) -> Document | None: ...


async def load_context(
    trips: Trips,
    versions: Versions,
    preferences: SavedPreferences,
    *,
    user_id: str,
    trip_id: str,
    question: str,
    history: tuple[Said, ...],
    today: date,
) -> AssistantContext | None:
    """None when the trip is gone (deleted while the question waited)."""
    doc = await trips.get(user_id=user_id, trip_id=trip_id)
    if doc is None:
        return None
    trip = to_trip(doc, today)
    version = None
    if trip.current_version_id:
        found = await versions.get(user_id=user_id, version_id=trip.current_version_id)
        if found is not None:
            version = ItineraryVersion.model_validate(
                {k: v for k, v in found.items() if k != "_id"}
            )
    saved = await preferences.get(user_id=user_id)
    prefs = None
    if saved:
        try:
            prefs = Preferences.model_validate(
                {k: v for k, v in saved.items() if k in Preferences.model_fields}
            )
        except ValidationError:
            prefs = None  # unreadable preferences are left out, never guessed
    return AssistantContext(
        trip=trip,
        version=version,
        version_id=trip.current_version_id if version is not None else None,
        preferences=prefs,
        history=history,
        question=question,
    )
