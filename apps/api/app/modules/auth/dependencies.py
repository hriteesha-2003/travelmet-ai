"""`current_user`: who is calling (T-103, AUTH-04, §12).

Like an Express `requireAuth` middleware that sets `req.user`, but declared per
route: add `user: CurrentUserDep` to a handler's parameters and FastAPI runs this
first. No valid access token → 401 `auth_required`, and the handler never runs.

The access token is trusted for its 15 minutes without a database lookup; that
is the trade §16.1 makes (short-lived tokens, revocable refresh tokens).
"""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import SettingsDep
from app.core.errors import AppError
from app.modules.auth.tokens import InvalidAccessToken, Role, decode_access_token

# auto_error=False: we raise our own envelope instead of FastAPI's default 403.
# It also makes /docs show an "Authorize" button for bearer tokens.
_bearer = HTTPBearer(auto_error=False, description="Access token from /auth/login")


@dataclass(frozen=True)
class CurrentUser:
    id: str
    role: Role


def _unauthorized() -> AppError:
    return AppError(
        401,
        "auth_required",
        "Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        claims = decode_access_token(credentials.credentials, settings)
    except InvalidAccessToken:
        raise _unauthorized() from None
    return CurrentUser(id=claims.user_id, role=claims.role)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
