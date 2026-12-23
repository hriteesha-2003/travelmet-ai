"""Auth business logic. Knows nothing about HTTP requests or MongoDB details."""

import logging

from app.core.errors import AppError
from app.modules.auth.passwords import hash_password_async
from app.modules.auth.repository import EmailTakenError, UserRepository
from app.modules.auth.schemas import RegisterRequest, UserPublic

logger = logging.getLogger(__name__)


async def register(repo: UserRepository, data: RegisterRequest) -> UserPublic:
    password_hash = await hash_password_async(data.password.get_secret_value())
    try:
        user = await repo.create(name=data.name, email=data.email, password_hash=password_hash)
    except EmailTakenError:
        # §16.8: no email in logs.
        logger.info("register_email_taken")
        raise AppError(409, "email_taken", "An account with this email already exists.") from None

    logger.info("user_registered", extra={"user_id": user.id})
    return UserPublic(
        id=user.id, name=user.name, email=user.email, created_at=user.created_at, role=user.role
    )


async def get_me(repo: UserRepository, user_id: str) -> UserPublic:
    """The signed-in user (GET /auth/me). 401 if the account no longer exists."""
    user = await repo.get_by_id(user_id)
    if user is None:
        # Valid token, deleted account (P1): treat as signed out, not as a 404.
        raise AppError(401, "auth_required", "Please sign in again.")
    return UserPublic(
        id=user.id, name=user.name, email=user.email, created_at=user.created_at, role=user.role
    )
