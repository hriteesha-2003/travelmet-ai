"""Login, refresh and logout: the session rules of blueprint §16.1 (T-102).

- Login (AUTH-02) checks the password and starts a new refresh-token family.
- Refresh rotates: the presented token is marked used and a new one in the same
  family is issued. Presenting an already-used token is reuse (AUTH-09): someone
  copied it, so the whole family is revoked and both parties must log in again.
- Logout (AUTH-03) revokes the whole family.

Every failure of refresh returns the same 401 to the client; the logs say why.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from app.core.config import Settings
from app.core.errors import AppError
from app.modules.auth.passwords import hash_password, verify_password_async
from app.modules.auth.permissions import DEMO_EMAIL
from app.modules.auth.repository import UserRecord, UserRepository
from app.modules.auth.schemas import UserPublic
from app.modules.auth.sessions_repository import RefreshTokenRepository
from app.modules.auth.tokens import create_access_token, hash_refresh_token, new_refresh_token

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IssuedSession:
    access_token: str
    expires_in: int
    refresh_token: str  # raw value: goes into the cookie, never stored
    user: UserPublic


def utcnow() -> datetime:
    # MongoDB keeps milliseconds; dropping microseconds keeps stored == returned.
    return datetime.now(UTC).replace(microsecond=0)


def invalid_credentials() -> AppError:
    # Same message whether the email or the password was wrong: don't reveal which.
    return AppError(401, "invalid_credentials", "Email or password is incorrect.")


def auth_required() -> AppError:
    return AppError(401, "auth_required", "Please sign in again.")


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password("timing-equaliser-not-a-real-password")


async def _issue(
    tokens: RefreshTokenRepository,
    settings: Settings,
    user: UserRecord,
    family_id: str,
    now: datetime,
) -> IssuedSession:
    refresh_token = new_refresh_token()
    await tokens.create(
        user_id=user.id,
        family_id=family_id,
        token_hash=hash_refresh_token(refresh_token),
        now=now,
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
    )
    access_token = create_access_token(user_id=user.id, role=user.role, settings=settings, now=now)
    return IssuedSession(
        access_token=access_token,
        expires_in=settings.access_token_ttl_s,
        refresh_token=refresh_token,
        user=UserPublic(
            id=user.id, name=user.name, email=user.email, created_at=user.created_at, role=user.role
        ),
    )


async def login(
    users: UserRepository,
    tokens: RefreshTokenRepository,
    settings: Settings,
    *,
    email: str,
    password: str,
    now: datetime | None = None,
) -> IssuedSession:
    now = now or utcnow()
    user = await users.get_by_email(email)
    if user is None:
        # Still spend the time of a real check, so response timing does not
        # reveal which emails have accounts.
        await verify_password_async(_dummy_hash(), password)
        logger.info("login_failed")
        raise invalid_credentials()
    if not await verify_password_async(user.password_hash, password):
        logger.info("login_failed", extra={"user_id": user.id})
        raise invalid_credentials()
    if user.role == "demo":
        # Its password is random and unknown, but the demo opens only by POST /auth/demo.
        logger.info("login_failed", extra={"user_id": user.id})
        raise invalid_credentials()

    family_id = uuid.uuid4().hex
    session = await _issue(tokens, settings, user, family_id, now)
    logger.info("login_succeeded", extra={"user_id": user.id, "family_id": family_id})
    return session


async def demo_login(
    users: UserRepository,
    tokens: RefreshTokenRepository,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> IssuedSession:
    """Sign in to the read-only demo account in one click (DISC-04, T-131).

    503 `demo_unavailable` when `scripts/seed_demo.py` hasn't run, or the account at
    the demo address isn't the demo one.
    """
    now = now or utcnow()
    user = await users.get_by_email(DEMO_EMAIL)
    if user is None or user.role != "demo":
        logger.warning("demo_unavailable", extra={"seeded": user is not None})
        raise AppError(503, "demo_unavailable", "The demo isn't available right now.")
    family_id = uuid.uuid4().hex
    session = await _issue(tokens, settings, user, family_id, now)
    logger.info("demo_login", extra={"user_id": user.id, "family_id": family_id})
    return session


async def refresh(
    users: UserRepository,
    tokens: RefreshTokenRepository,
    settings: Settings,
    *,
    refresh_token: str | None,
    now: datetime | None = None,
) -> IssuedSession:
    now = now or utcnow()
    if not refresh_token:
        raise auth_required()

    token_hash = hash_refresh_token(refresh_token)
    record = await tokens.find_by_hash(token_hash)
    if record is None:
        logger.info("refresh_rejected", extra={"reason": "unknown"})
        raise auth_required()
    log = {"user_id": record.user_id, "family_id": record.family_id}

    if record.revoked:
        logger.info("refresh_rejected", extra={**log, "reason": "revoked"})
        raise auth_required()
    if record.rotated_at is not None or not await tokens.mark_rotated(token_hash, now):
        # AUTH-09: an already-used token came back. Lose the race or replay, the
        # answer is the same: end this sign-in everywhere.
        revoked = await tokens.revoke_family(user_id=record.user_id, family_id=record.family_id)
        logger.warning("refresh_token_reuse", extra={**log, "revoked": revoked})
        raise auth_required()
    if record.expires_at <= now:
        logger.info("refresh_rejected", extra={**log, "reason": "expired"})
        raise auth_required()

    user = await users.get_by_id(record.user_id)
    if user is None:  # account deleted (P1) while the cookie was still around
        await tokens.revoke_family(user_id=record.user_id, family_id=record.family_id)
        logger.info("refresh_rejected", extra={**log, "reason": "no_user"})
        raise auth_required()

    session = await _issue(tokens, settings, user, record.family_id, now)
    logger.info("refresh_rotated", extra=log)
    return session


async def logout(tokens: RefreshTokenRepository, *, refresh_token: str | None) -> None:
    """Idempotent: no cookie, unknown or already-revoked token all just succeed."""
    if not refresh_token:
        return
    record = await tokens.find_by_hash(hash_refresh_token(refresh_token))
    if record is None:
        return
    await tokens.revoke_family(user_id=record.user_id, family_id=record.family_id)
    logger.info("logout", extra={"user_id": record.user_id, "family_id": record.family_id})
