"""HTTP routes for auth (§12.2), mounted under /api/v1. Thin: parse, call, respond.

The refresh token lives only in an httpOnly cookie scoped to /api/v1/auth, so the
browser sends it to these routes and nowhere else, and page JavaScript cannot
read it (§16.1).
"""

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Request, Response, status
from fastapi.responses import JSONResponse

from app.core.clock import ClockDep
from app.core.config import Settings, SettingsDep
from app.core.errors import AppError, error_response
from app.core.rate_limit import RateLimiterDep
from app.modules.auth import account, service, sessions
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.auth.repository import UserRepoDep
from app.modules.auth.resets_repository import ResetRepoDep
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    ResetRequest,
    SessionResponse,
    UserPublic,
)
from app.modules.auth.sessions_repository import RefreshTokenRepoDep

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "tm_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"
CSRF_HEADER = "X-Travelmet-CSRF"


def require_csrf_guard(
    request: Request,
    settings: SettingsDep,
    csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> None:
    """§16.1 CSRF check for the cookie-bearing routes (refresh, logout).

    A forged cross-site form or <img> cannot set a custom header, and the Origin
    header must be one of our own web origins. SameSite=Strict is the second layer.
    """
    origin = request.headers.get("origin")
    if csrf != "1" or origin not in settings.web_origins:
        raise AppError(403, "csrf_rejected", "This request was blocked for your security.")


CsrfGuard = Depends(require_csrf_guard)
RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=settings.refresh_token_ttl_days * 24 * 3600,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )


def _session_body(session: sessions.IssuedSession) -> SessionResponse:
    return SessionResponse(
        access_token=session.access_token, expires_in=session.expires_in, user=session.user
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, repo: UserRepoDep) -> UserPublic:
    """Create an account (AUTH-01). 409 `email_taken` if the email is already registered."""
    return await service.register(repo, body)


@router.get("/me")
async def me(user: CurrentUserDep, users: UserRepoDep) -> UserPublic:
    """The signed-in user (§12.2). Needs `Authorization: Bearer <access token>`."""
    return await service.get_me(users, user.id)


@router.post("/login")
async def login(
    body: LoginRequest,
    response: Response,
    users: UserRepoDep,
    tokens: RefreshTokenRepoDep,
    settings: SettingsDep,
) -> SessionResponse:
    """Sign in (AUTH-02). Sets the refresh cookie. 401 `invalid_credentials` on mismatch."""
    session = await sessions.login(
        users, tokens, settings, email=body.email, password=body.password.get_secret_value()
    )
    _set_refresh_cookie(response, session.refresh_token, settings)
    return _session_body(session)


@router.post("/demo")
async def demo(
    response: Response,
    users: UserRepoDep,
    tokens: RefreshTokenRepoDep,
    settings: SettingsDep,
) -> SessionResponse:
    """Sign in to the read-only demo account (DISC-04). No credentials: one click.

    Sets the refresh cookie like login. 503 `demo_unavailable` when it isn't seeded.
    """
    session = await sessions.demo_login(users, tokens, settings)
    _set_refresh_cookie(response, session.refresh_token, settings)
    return _session_body(session)


@router.post("/refresh", dependencies=[CsrfGuard], response_model=SessionResponse)
async def refresh(
    users: UserRepoDep,
    tokens: RefreshTokenRepoDep,
    settings: SettingsDep,
    refresh_token: RefreshCookie = None,
) -> Response:
    """New access token; rotates the refresh cookie (AUTH-02, AUTH-09).

    Any failure is 401 `auth_required` and clears the cookie.
    """
    try:
        session = await sessions.refresh(users, tokens, settings, refresh_token=refresh_token)
    except AppError as exc:
        failed = error_response(exc.status_code, exc.code, exc.message, exc.details)
        clear_refresh_cookie(failed, settings)
        return failed
    ok = JSONResponse(_session_body(session).model_dump(mode="json"))
    _set_refresh_cookie(ok, session.refresh_token, settings)
    return ok


@router.post("/logout", dependencies=[CsrfGuard], status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    tokens: RefreshTokenRepoDep,
    settings: SettingsDep,
    refresh_token: RefreshCookie = None,
) -> Response:
    """Revoke this sign-in everywhere (AUTH-03) and clear the cookie. Always 204."""
    await sessions.logout(tokens, refresh_token=refresh_token)
    done = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(done, settings)
    return done


@router.post("/password/change", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordRequest,
    user: CurrentUserDep,
    users: UserRepoDep,
    tokens: RefreshTokenRepoDep,
    limiter: RateLimiterDep,
    clock: ClockDep,
    refresh_token: RefreshCookie = None,
) -> Response:
    """Change the password (AUTH-05). Needs the current one: 400 `wrong_password`.

    Every other sign-in ends; this browser's stays (its refresh cookie, which this
    route can see, names it). 429 `rate_limited` past 5 password checks in 15 minutes.
    403 `demo_read_only` for the demo account.
    """
    await account.change_password(
        users,
        tokens,
        limiter,
        user_id=user.id,
        role=user.role,
        current=body.current_password.get_secret_value(),
        new=body.new_password.get_secret_value(),
        refresh_token=refresh_token,
        now=clock(),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/reset-request", status_code=status.HTTP_202_ACCEPTED)
async def request_password_reset(
    body: ResetRequest,
    users: UserRepoDep,
    resets: ResetRepoDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """Ask for a reset link (AUTH-06): single-use, valid for 30 minutes.

    Always 202, whether or not the email has an account. In development the link is
    written to the server log; production has no mailer yet: 503 `reset_unavailable`.
    429 `rate_limited` past 3 requests an hour for one email.
    """
    await account.request_reset(users, resets, limiter, settings, email=body.email, now=clock())
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    body: ResetPasswordRequest,
    users: UserRepoDep,
    resets: ResetRepoDep,
    tokens: RefreshTokenRepoDep,
    clock: ClockDep,
) -> Response:
    """Set a new password with the link's token (AUTH-06), then every sign-in ends.

    400 `reset_invalid` when the link is unknown, used or expired.
    """
    await account.reset_password(
        users,
        resets,
        tokens,
        token=body.token,
        new=body.new_password.get_secret_value(),
        now=clock(),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
