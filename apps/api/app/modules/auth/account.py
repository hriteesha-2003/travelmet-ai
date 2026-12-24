"""Passwords after sign-up: change (AUTH-05) and reset by link (AUTH-06), T-309.

- **Change** needs the current password. The other sign-ins end; this one stays.
- **Reset** sends a single-use link valid for 30 minutes. With no mailer yet, the link
  goes to the server log in development (AUTH-06 allows this), and production answers
  503 `reset_unavailable`. A request gets the same answer whether or not the email has
  an account. Using the link ends every sign-in.
- **Limits:** checking a password is a guess, so each user gets
  `PASSWORD_ATTEMPTS` checks a window. Reset links are limited per email. If the limit
  store is down they go on unchecked, with a warning, as search does (ADR 0029).
"""

import hashlib
import logging
import math
from datetime import datetime, timedelta

from app.core.config import Settings
from app.core.errors import AppError, DependencyDown
from app.core.rate_limit import RateLimiter, rate_limited
from app.modules.auth.passwords import hash_password_async, verify_password_async
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.repository import UserRecord, UserRepository
from app.modules.auth.resets_repository import ResetRepository
from app.modules.auth.sessions import auth_required
from app.modules.auth.sessions_repository import RefreshTokenRepository
from app.modules.auth.tokens import Role, hash_refresh_token, new_refresh_token

logger = logging.getLogger(__name__)

PASSWORD_ATTEMPTS, PASSWORD_WINDOW_S = 5, 15 * 60
RESET_REQUESTS, RESET_WINDOW_S = 3, 3600
RESET_TTL = timedelta(minutes=30)  # AUTH-06
RESET_PATH = "/reset-password"


def wrong_password() -> AppError:
    return AppError(400, "wrong_password", "Your current password is incorrect.")


def reset_invalid() -> AppError:
    return AppError(
        400, "reset_invalid", "This reset link is invalid or has expired. Ask for a new one."
    )


async def limit(
    limiter: RateLimiter, key: str, *, attempts: int, window_s: int, now: datetime
) -> None:
    """Count one attempt; 429 past `attempts` in any `window_s` seconds."""
    try:
        decision = await limiter.hit(key, limit=attempts, window_s=window_s, now=now)
    except DependencyDown:
        logger.warning("auth_limit_unchecked", extra={"limit": key.split(":", 1)[0]})
        return
    if not decision.allowed:
        minutes = math.ceil(decision.retry_after_s / 60)
        raise rate_limited(
            decision.retry_after_s,
            f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        )


async def check_password(
    users: UserRepository,
    limiter: RateLimiter,
    *,
    user_id: str,
    password: str,
    now: datetime,
) -> UserRecord:
    """The signed-in user, once their password is confirmed (AUTH-05, AUTH-07).
    401 if the account is gone, 400 `wrong_password`, 429 past the limit."""
    await limit(
        limiter,
        f"password:{user_id}",
        attempts=PASSWORD_ATTEMPTS,
        window_s=PASSWORD_WINDOW_S,
        now=now,
    )
    user = await users.get_by_id(user_id)
    if user is None:
        raise auth_required()
    if not await verify_password_async(user.password_hash, password):
        logger.info("password_check_failed", extra={"user_id": user_id})
        raise wrong_password()
    return user


async def change_password(
    users: UserRepository,
    tokens: RefreshTokenRepository,
    limiter: RateLimiter,
    *,
    user_id: str,
    role: Role,
    current: str,
    new: str,
    refresh_token: str | None,
    now: datetime,
) -> None:
    """AUTH-05. This browser's sign-in (its refresh cookie) stays; the others end."""
    ensure_can_write(role)
    await check_password(users, limiter, user_id=user_id, password=current, now=now)
    await users.set_password_hash(user_id, await hash_password_async(new))
    keep = None
    if refresh_token:
        record = await tokens.find_by_hash(hash_refresh_token(refresh_token))
        if record is not None and record.user_id == user_id and not record.revoked:
            keep = record.family_id
    revoked = await tokens.revoke_all(user_id=user_id, keep_family=keep)
    logger.info("password_changed", extra={"user_id": user_id, "sessions_revoked": revoked})


async def request_reset(
    users: UserRepository,
    resets: ResetRepository,
    limiter: RateLimiter,
    settings: Settings,
    *,
    email: str,
    now: datetime,
) -> None:
    """AUTH-06. Says nothing about whether the email has an account."""
    if settings.app_env == "production":
        # No mailer yet, and production must never log a reset link.
        raise AppError(
            503,
            "reset_unavailable",
            "Password reset by email isn't available yet. Contact the site's operator.",
        )
    # The key holds a hash of the email, never the email itself (§16.8).
    digest = hashlib.sha256(email.encode()).hexdigest()[:32]
    await limit(
        limiter, f"reset:{digest}", attempts=RESET_REQUESTS, window_s=RESET_WINDOW_S, now=now
    )
    user = await users.get_by_email(email)
    if user is None or user.role == "demo":
        logger.info("password_reset_not_sent")
        return
    token = new_refresh_token()
    await resets.create(
        user_id=user.id, token_hash=hash_refresh_token(token), now=now, expires_at=now + RESET_TTL
    )
    link = f"{settings.web_origins[0]}{RESET_PATH}?token={token}"
    # AUTH-06, development only: the link stands in for the email.
    logger.warning("password_reset_link", extra={"user_id": user.id, "reset_link": link})


async def reset_password(
    users: UserRepository,
    resets: ResetRepository,
    tokens: RefreshTokenRepository,
    *,
    token: str,
    new: str,
    now: datetime,
) -> None:
    """AUTH-06. 400 `reset_invalid` for an unknown, used or expired link."""
    record = await resets.use(hash_refresh_token(token), now)
    if record is None:
        raise reset_invalid()
    if not await users.set_password_hash(record.user_id, await hash_password_async(new)):
        raise reset_invalid()  # the account was deleted after the link was sent
    revoked = await tokens.revoke_all(user_id=record.user_id)
    await resets.delete_all(user_id=record.user_id)
    logger.info("password_reset", extra={"user_id": record.user_id, "sessions_revoked": revoked})
