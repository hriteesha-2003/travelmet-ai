"""Shapes for /users/me (PREF-01 to PREF-05, AUTH-05 to AUTH-07, §11.1, §12.2).

Preferences use the trip form's own choices (app/modules/trips/options.py), so a saved
preference is always a valid trip choice and can pre-fill the form (PREF-03).
"""

from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.auth.schemas import Name
from app.modules.trips.options import (
    MAX_INTERESTS,
    BudgetBand,
    Interest,
    Pace,
    StayTier,
    Style,
    Transport,
)

# PREF-04: stored as flags, never as free text. The Planner may get them only as
# constraints (§16.6).
AccessFlag = Literal["step_free", "limited_walking"]


class Preferences(BaseModel):
    """What the user chose in onboarding or on their profile. Every field is optional:
    skipping a question leaves it empty, and the trip form keeps its own default."""

    model_config = ConfigDict(extra="forbid")

    styles: list[Style] = Field(default_factory=list, max_length=len(get_args(Style)))
    interests: list[Interest] = Field(default_factory=list, max_length=MAX_INTERESTS)
    budget_band: BudgetBand | None = None
    stay_tier: StayTier | None = None
    transport: Transport | None = None
    pace: Pace | None = None
    access_flags: list[AccessFlag] = Field(
        default_factory=list, max_length=len(get_args(AccessFlag))
    )

    @field_validator("styles", "interests", "access_flags")
    @classmethod
    def no_repeats(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Pick each one once.")
        return value


class PreferencesRead(Preferences):
    model_config = ConfigDict(extra="forbid")

    saved_at: datetime | None = Field(
        default=None, description="When they were last saved; null if never"
    )


class ProfileUpdate(BaseModel):
    """PREF-05: the name. The email can't be changed in V1."""

    model_config = ConfigDict(extra="forbid")

    name: Name
