"""HTTP routes for the signed-in user's own data (§12.2), under /api/v1/users/me."""

from fastapi import APIRouter, Response, status

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.auth.repository import UserRepoDep
from app.modules.auth.router import clear_refresh_cookie
from app.modules.auth.schemas import PasswordCheck, UserPublic
from app.modules.users import service
from app.modules.users.account_repository import AccountRepoDep
from app.modules.users.preferences_repository import PreferencesRepoDep
from app.modules.users.schemas import Preferences, PreferencesRead, ProfileUpdate

router = APIRouter(prefix="/users/me", tags=["users"])


@router.get("/preferences")
async def get_preferences(user: CurrentUserDep, prefs: PreferencesRepoDep) -> PreferencesRead:
    """Saved preferences (PREF-02). Never saved: every field empty and `saved_at` null."""
    return await service.get_preferences(prefs, user_id=user.id)


@router.put("/preferences")
async def put_preferences(
    body: Preferences, user: CurrentUserDep, prefs: PreferencesRepoDep, clock: ClockDep
) -> PreferencesRead:
    """Save preferences (PREF-01, PREF-02), replacing what was saved before.

    They pre-fill new trips; a trip's own choices override them (PREF-03).
    403 `demo_read_only` for the demo account.
    """
    return await service.save_preferences(
        prefs, user_id=user.id, role=user.role, body=body, now=clock()
    )


@router.get("/profile")
async def get_profile(user: CurrentUserDep, users: UserRepoDep) -> UserPublic:
    """Name, email and when the account was made (PREF-05)."""
    return await service.get_profile(users, user_id=user.id)


@router.put("/profile")
async def put_profile(body: ProfileUpdate, user: CurrentUserDep, users: UserRepoDep) -> UserPublic:
    """Change the name (PREF-05). 403 `demo_read_only` for the demo account."""
    return await service.set_name(users, user_id=user.id, role=user.role, name=body.name)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    body: PasswordCheck,
    user: CurrentUserDep,
    users: UserRepoDep,
    accounts: AccountRepoDep,
    limiter: RateLimiterDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> Response:
    """Delete the account and everything it owns, now (AUTH-07, §16.9).

    Needs the password: 400 `wrong_password`, 429 `rate_limited` past 5 checks in 15
    minutes. 409 `job_running` while a plan is being made. 403 `demo_read_only` for the
    demo account. Clears the refresh cookie: there is no session left to refresh.
    """
    await service.delete_account(
        users,
        accounts,
        limiter,
        user_id=user.id,
        role=user.role,
        password=body.password.get_secret_value(),
        now=clock(),
    )
    done = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_refresh_cookie(done, settings)
    return done
