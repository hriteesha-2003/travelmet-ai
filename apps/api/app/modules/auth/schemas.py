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


def check_new_password(value: SecretStr) -> SecretStr:
    """The rules for any password a user chooses: sign-up, change and reset (AUTH-01)."""
    password = value.get_secret_value()
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise ValueError(f"Use at most {MAX_LENGTH} characters.")
    if is_common(password):
        raise ValueError("This password is too common. Choose a less guessable one.")
    return value


def cap_password(value: SecretStr) -> SecretStr:
    """A password to check, not to set: no rules, only a cap, so no one can make the
    server hash megabytes of input."""
    if len(value.get_secret_value()) > 1024:
        raise ValueError("Password is too long.")
    return value


# Lengths in the schema too, for the frontend; the validator gives readable messages.
NEW_PASSWORD = Field(json_schema_extra={"minLength": MIN_LENGTH, "maxLength": MAX_LENGTH})
CHECKED_PASSWORD = Field(json_schema_extra={"maxLength": 1024})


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
        return check_new_password(value)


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
        return cap_password(value)


class ChangePasswordRequest(BaseModel):
    """AUTH-05: the current password, then the new one."""

    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr = CHECKED_PASSWORD
    new_password: SecretStr = NEW_PASSWORD

    _cap = field_validator("current_password")(cap_password)
    _check = field_validator("new_password")(check_new_password)


class ResetRequest(BaseModel):
    """AUTH-06: ask for a reset link. The answer is the same whether or not the email
    has an account."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, value: str) -> str:
        return value.strip().lower()


class ResetPasswordRequest(BaseModel):
    """AUTH-06: the token from the link, and the new password."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=200)
    new_password: SecretStr = NEW_PASSWORD

    _check = field_validator("new_password")(check_new_password)


class PasswordCheck(BaseModel):
    """The current password, to confirm something that can't be undone (AUTH-07)."""

    model_config = ConfigDict(extra="forbid")

    password: SecretStr = CHECKED_PASSWORD

    _cap = field_validator("password")(cap_password)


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
