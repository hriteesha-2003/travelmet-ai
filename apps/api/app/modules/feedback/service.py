"""Rating a stop, a plan or an assistant reply (PERS-01, T-306).

`POST /feedback`, in order:

1. The demo account can't rate (403 `demo_read_only`, §16.2): it writes nothing.
2. The target must be the user's (AUTH-04), else 404, the same as a missing one: a
   stop's version (`version_not_found`), then the stop in it (`activity_not_found`);
   a plan's version (`version_not_found`); a reply in the trip's chat, the assistant's
   and not a failed one (`message_not_found`).
3. The rating is saved with its trip and, for a stop, what the place was (its id, name
   and kind), so it keeps its meaning when the plan changes or is deleted (PERS-02).
"""

from datetime import datetime
from typing import Any, Protocol

from app.core.db import Document
from app.core.ownership import not_found
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.feedback.schemas import (
    MAX_LISTED,
    ActivityTarget,
    Feedback,
    FeedbackList,
    ItineraryTarget,
    Rate,
    TargetType,
)
from app.modules.feedback.signals import SignalsRead, signals_from


class Versions(Protocol):
    async def get(self, *, user_id: str, version_id: str) -> Document | None: ...


class Conversations(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


class Ratings(Protocol):
    async def rate(self, *, user_id: str, fields: dict[str, Any], now: datetime) -> Document: ...

    async def find(
        self, *, user_id: str, trip_id: str | None, target_type: str | None, limit: int
    ) -> list[Document]: ...

    async def delete_for(self, *, user_id: str, target_type: str) -> int: ...


def _stop(version: Document, activity_id: str) -> Document | None:
    for day in version.get("days", []):
        for stop in day.get("slots", []):
            if stop.get("id") == activity_id:
                found: Document = stop
                return found
    return None


async def rate(
    versions: Versions,
    conversations: Conversations,
    ratings: Ratings,
    *,
    user_id: str,
    role: Role,
    body: Rate,
    now: datetime,
) -> Feedback:
    ensure_can_write(role)
    target = body.target
    place: dict[str, Any] | None = None
    if isinstance(target, ActivityTarget | ItineraryTarget):
        version_id = target.version_id if isinstance(target, ActivityTarget) else target.id
        version = await versions.get(user_id=user_id, version_id=version_id)
        if version is None:
            raise not_found("version")
        trip_id = str(version["trip_id"])
        if isinstance(target, ActivityTarget):
            stop = _stop(version, target.id)
            if stop is None:
                raise not_found("activity")
            where = stop["place"]
            name = where["name"].get("value")
            place = {"id": where["id"], "name": name, "kind": where.get("kind")}
    else:
        chat = await conversations.get(user_id=user_id, trip_id=target.trip_id)
        messages = chat.get("messages", []) if chat else []
        reply = next((m for m in messages if m.get("id") == target.id), None)
        if reply is None or reply.get("role") != "assistant" or reply.get("failed"):
            raise not_found("message")
        trip_id = target.trip_id
    saved = await ratings.rate(
        user_id=user_id,
        fields={
            "target": target.model_dump(),
            "trip_id": trip_id,
            "rating": body.rating,
            "reason": body.reason,
            "place": place,
        },
        now=now,
    )
    return Feedback.model_validate(saved)


async def list_ratings(
    ratings: Ratings, *, user_id: str, trip_id: str | None, target_type: TargetType | None
) -> FeedbackList:
    found = await ratings.find(
        user_id=user_id, trip_id=trip_id, target_type=target_type, limit=MAX_LISTED
    )
    return FeedbackList(items=[Feedback.model_validate(doc) for doc in found])


async def learned(ratings: Ratings, *, user_id: str) -> SignalsRead:
    """PERS-03 (T-308): the signals new plans use, from the newest stop ratings, as
    planning reads them (app/planning/nodes/context.py)."""
    found = await ratings.find(
        user_id=user_id, trip_id=None, target_type="activity", limit=MAX_LISTED
    )
    return signals_from(found).read()


async def clear_learned(ratings: Ratings, *, user_id: str, role: Role) -> int:
    """PERS-03: forget what was learned, by deleting what it was learned from: the
    user's stop ratings. Plan and reply ratings stay; they teach nothing."""
    ensure_can_write(role)
    return await ratings.delete_for(user_id=user_id, target_type="activity")
