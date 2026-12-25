"""The assistant's history (ASST-06, T-301): scoped to the trip and its owner."""

from typing import Protocol

from app.core.db import Document
from app.core.ownership import not_found
from app.modules.assistant.schemas import Conversation, Message


class Trips(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


class Conversations(Protocol):
    async def get(self, *, user_id: str, trip_id: str) -> Document | None: ...


async def history(
    trips: Trips, conversations: Conversations, *, user_id: str, trip_id: str
) -> Conversation:
    """The trip's chat, oldest first. Another user's trip is a 404, as a missing one
    (AUTH-04); a trip with no chat yet has an empty one."""
    if await trips.get(user_id=user_id, trip_id=trip_id) is None:
        raise not_found("trip")
    doc = await conversations.get(user_id=user_id, trip_id=trip_id) or {}
    return Conversation(
        trip_id=trip_id,
        messages=[Message.model_validate(m) for m in doc.get("messages", [])],
        updated_at=doc.get("updated_at"),
    )
