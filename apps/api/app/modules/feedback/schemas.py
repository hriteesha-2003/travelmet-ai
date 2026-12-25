"""Ratings (PERS-01, T-306): thumbs up or down on a stop, a whole plan or an assistant
reply, with an optional reason.

A reason is one of a closed set, not typed text: a rating then holds no personal
details and nothing to scrub (§16.4, §16.8), and later steps can count reasons
(PERS-02). Each kind of target has its own reasons.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TargetType = Literal["activity", "itinerary", "assistant_reply"]
Rating = Literal["up", "down"]
Reason = Literal[
    "my_interest",
    "good_value",
    "helpful",
    "not_my_interest",
    "too_expensive",
    "too_far",
    "too_rushed",
    "wrong_information",
    "not_helpful",
]

# The reasons a rating may give, by target and rating.
REASONS: dict[TargetType, dict[Rating, tuple[Reason, ...]]] = {
    "activity": {
        "up": ("my_interest", "good_value"),
        "down": ("not_my_interest", "too_expensive", "too_far", "wrong_information"),
    },
    "itinerary": {
        "up": ("my_interest", "good_value"),
        "down": ("not_my_interest", "too_expensive", "too_rushed", "wrong_information"),
    },
    "assistant_reply": {
        "up": ("helpful",),
        "down": ("not_helpful", "wrong_information"),
    },
}

Id = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivityTarget(_Strict):
    """A stop in one version of a plan: stop ids are unique only within a version."""

    type: Literal["activity"]
    id: Id
    version_id: Id


class ItineraryTarget(_Strict):
    """A whole plan: one version of it."""

    type: Literal["itinerary"]
    id: Id


class ReplyTarget(_Strict):
    """One of the assistant's replies, in the trip's chat."""

    type: Literal["assistant_reply"]
    id: Id
    trip_id: Id


Target = Annotated[ActivityTarget | ItineraryTarget | ReplyTarget, Field(discriminator="type")]


class Rate(_Strict):
    """`POST /feedback`: the whole rating. Rating the same thing again replaces it."""

    target: Target
    rating: Rating
    reason: Reason | None = None

    @model_validator(mode="after")
    def _reason_fits(self) -> "Rate":
        allowed = REASONS[self.target.type][self.rating]
        if self.reason is not None and self.reason not in allowed:
            raise ValueError(
                f"A thumbs {self.rating} on this can give one of these reasons: "
                + ", ".join(allowed)
            )
        return self


class RatedPlace(BaseModel):
    """What a rated stop was, kept with the rating: the plan may change or be deleted."""

    id: str
    name: str | None
    kind: str | None  # None for plans made before places recorded it


class Feedback(BaseModel):
    id: str
    target: Target
    trip_id: str
    rating: Rating
    reason: Reason | None
    place: RatedPlace | None = None  # stops only
    created_at: datetime
    updated_at: datetime


MAX_LISTED = 500


class FeedbackList(BaseModel):
    """The newest ratings first, at most MAX_LISTED."""

    items: list[Feedback]
