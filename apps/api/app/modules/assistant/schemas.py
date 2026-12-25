"""The assistant's conversation (§11.1 `conversations`, ASST-06, T-301).

One conversation per trip and user. Messages are capped: the oldest go first, so a long
chat never grows the document past MongoDB's limit or the model's context.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGES = 200  # kept per conversation (§11.1 "capped")
MAX_MESSAGE_CHARS = 4000  # one message, either side
INACTIVE_DAYS = 180  # §11.1: TTL after 180 days of inactivity

Role = Literal["user", "assistant"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    role: Role
    text: str = Field(max_length=MAX_MESSAGE_CHARS)
    created_at: datetime


class Conversation(BaseModel):
    """GET /trips/{id}/assistant/messages: the trip's chat, oldest first."""

    trip_id: str
    messages: list[Message]
    updated_at: datetime | None  # None: nothing said yet
