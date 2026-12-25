"""The assistant's conversation (§11.1 `conversations`, ASST-06, T-301) and sending
to it (ASST-02, PLAT-09, T-303).

One conversation per trip and user. Messages are capped: the oldest go first, so a long
chat never grows the document past MongoDB's limit or the model's context.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_MESSAGES = 200  # kept per conversation (§11.1 "capped")
MAX_MESSAGE_CHARS = 4000  # one message, either side
MAX_QUESTION_CHARS = 1000  # one question: all of it reaches the model (T-303)
INACTIVE_DAYS = 180  # §11.1: TTL after 180 days of inactivity

Role = Literal["user", "assistant"]


class ToolUse(BaseModel):
    """A lookup the answer was written from (ASST-03)."""

    model_config = ConfigDict(extra="forbid")

    name: Literal["itinerary", "budget", "weather", "nearby_places"]
    status: Literal["ok", "unavailable"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    role: Role
    text: str = Field(max_length=MAX_MESSAGE_CHARS)
    created_at: datetime
    # The traveller's question: the job answering it. The reply: the job that wrote it.
    job_id: str | None = None
    tools: list[ToolUse] = Field(default_factory=list)
    # What was unavailable, in our words, whatever the model wrote (§14, T-302).
    notices: list[str] = Field(default_factory=list)
    # No answer could be written: `text` says why, in our words, not the model's.
    failed: bool = False


class SendMessage(BaseModel):
    """`POST /trips/{id}/assistant/messages`."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)

    @field_validator("text")
    @classmethod
    def _not_blank(cls, text: str) -> str:
        text = text.strip()
        if not text:
            raise ValueError("Write a question first.")
        return text


class MessageAccepted(BaseModel):
    """`202`: the question as saved, and the job writing the answer. Follow
    `GET /jobs/{job_id}/events`: `assistant.delta` events carry the answer piece by
    piece in `data.text`, then `job.succeeded` (or `job.failed`) ends it."""

    job_id: str
    message: Message


class Conversation(BaseModel):
    """GET /trips/{id}/assistant/messages: the trip's chat, oldest first."""

    trip_id: str
    messages: list[Message]
    updated_at: datetime | None  # None: nothing said yet
