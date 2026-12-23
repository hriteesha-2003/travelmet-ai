"""Request and response shapes for auth endpoints (AUTH-01).

Like Zod schemas on an Express route: FastAPI validates the body against these
before the handler runs, and failures become a 422 `validation_error` envelope.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
)

from app.modules.auth.passwords import MAX_LENGTH, MIN_LENGTH, is_common
from app.modules.auth.tokens import Role

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    email: EmailStr = Field(max_length=254)
    # SecretStr prints as '**********', so logging this model can never leak it (§16).
    # Not stripped: spaces are allowed in passwords and must be kept as typed.
    # Lengths are checked in the validator below for readable messages; the schema
    # extra keeps them in the OpenAPI spec for the frontend.
    password: SecretStr = Field(
        json_schema_extra={"minLength": MIN_LENGTH, "maxLength": MAX_LENGTH}
    )

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        # AUTH-01: emails are unique case-insensitively, so they are stored lowercased.
        return value.strip().lower()

    @field_validator("password")
    @classmethod
    def check_password(cls, value: SecretStr) -> SecretStr:
        password = value.get_secret_value()
        if len(password) < MIN_LENGTH:
            raise ValueError(f"Use at least {MIN_LENGTH} characters.")
        if len(password) > MAX_LENGTH:
            raise ValueError(f"Use at most {MAX_LENGTH} characters.")
        if is_common(password):
            raise ValueError("This password is too common. Choose a less guessable one.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    # No policy checks at login: only "does it match". The cap stops someone
    # making the server hash megabytes of input.
    password: SecretStr = Field(json_schema_extra={"maxLength": 1024})

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("password")
    @classmethod
    def cap_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) > 1024:
            raise ValueError("Password is too long.")
        return value


class UserPublic(BaseModel):
    """A user as the API returns it. Never includes the password hash."""

    id: str
    name: str
    email: str
    created_at: datetime
    role: Role  # "demo": read-only, so the app hides what it can't do (T-131)


class SessionResponse(BaseModel):
    """Returned by login and refresh. The refresh token is not here: it travels
    only in the httpOnly cookie, out of reach of page JavaScript."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # seconds until the access token expires
    user: UserPublic
