"""Rules for /users/me (PREF-02, PREF-05, AUTH-07, §16.2)."""

import logging
from datetime import datetime

from app.core.errors import AppError
from app.core.rate_limit import RateLimiter
from app.modules.auth.account import check_password
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.repository import UserRecord, UserRepository
from app.modules.auth.schemas import UserPublic
from app.modules.auth.sessions import auth_required
from app.modules.auth.tokens import Role
from app.modules.users.account_repository import AccountRepository
from app.modules.users.preferences_repository import PreferencesRepository
from app.modules.users.schemas import Preferences, PreferencesRead

logger = logging.getLogger(__name__)


def _public(user: UserRecord) -> UserPublic:
    return UserPublic(
        id=user.id, name=user.name, email=user.email, created_at=user.created_at, role=user.role
    )


async def get_profile(users: UserRepository, *, user_id: str) -> UserPublic:
    user = await users.get_by_id(user_id)
    if user is None:
        raise auth_required()  # a valid token for a deleted account: signed out
    return _public(user)


async def set_name(users: UserRepository, *, user_id: str, role: Role, name: str) -> UserPublic:
    ensure_can_write(role)
    user = await users.set_name(user_id, name)
    if user is None:
        raise auth_required()
    return _public(user)


async def delete_account(
    users: UserRepository,
    accounts: AccountRepository,
    limiter: RateLimiter,
    *,
    user_id: str,
    role: Role,
    password: str,
    now: datetime,
) -> None:
    """AUTH-07: the account and all it owns, after the password is confirmed.

    409 `job_running` while a plan is being made: it would write after the delete.
    """
    ensure_can_write(role)
    await check_password(users, limiter, user_id=user_id, password=password, now=now)
    if await accounts.has_active_job(user_id=user_id):
        raise AppError(
            409,
            "job_running",
            "A plan is being made for one of your trips. Delete your account when it has finished.",
        )
    deleted = await accounts.delete_all(user_id=user_id)
    logger.info("account_deleted", extra={"user_id": user_id, "deleted": deleted})


async def get_preferences(prefs: PreferencesRepository, *, user_id: str) -> PreferencesRead:
    """The saved preferences, or empty ones (saved_at null) if none were saved."""
    doc = await prefs.get(user_id=user_id)
    return PreferencesRead.model_validate(doc) if doc else PreferencesRead()


async def save_preferences(
    prefs: PreferencesRepository,
    *,
    user_id: str,
    role: Role,
    body: Preferences,
    now: datetime,
) -> PreferencesRead:
    """Replace them all: a field left out is cleared, as the form sends every field."""
    ensure_can_write(role)  # the demo is read-only (§16.2)
    await prefs.put(user_id=user_id, values=body.model_dump(), now=now)
    return PreferencesRead(**body.model_dump(), saved_at=now)
