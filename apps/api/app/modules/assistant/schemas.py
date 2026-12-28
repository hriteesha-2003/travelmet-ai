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

    name: Literal["itinerary", "budget", "weather", "nearby_places", "propose_change"]
    status: Literal["ok", "unavailable"]


ChangeAction = Literal["remove", "move", "retime", "pin", "unpin"]


class ProposedEdit(BaseModel):
    """One change of a proposal, in the plan's own edit terms (ASST-04, T-304)."""

    model_config = ConfigDict(extra="forbid")

    activity_id: str
    action: ChangeAction
    day: int | None = None  # move: to this day
    position: int | None = None  # move: 1 is the day's first stop; none, the last
    start: str | None = None  # retime: "HH:MM"
    summary: str  # ours, from the plan: "Remove Hawa Mahal from day 2"


class Proposal(BaseModel):
    """A change the assistant suggests. Nothing changes until the traveller presses
    Apply: `POST /trips/{id}/assistant/proposals/{proposal_id}/apply`."""

    model_config = ConfigDict(extra="forbid")

    id: str
    version_id: str  # the version it changes, at `revision`
    revision: int
    changes: list[ProposedEdit] = Field(min_length=1)
    # The budget's typical total before and after, worked out in code (BUD-04).
    typical_before: str | None = None
    typical_after: str | None = None
    status: Literal["proposed", "applied"] = "proposed"
    applied_version_id: str | None = None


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
    proposal: Proposal | None = None  # a change the reply suggests (T-304)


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
