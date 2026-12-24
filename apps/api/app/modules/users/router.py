"""HTTP routes for the signed-in user's own data (§12.2), under /api/v1/users/me."""

from fastapi import APIRouter

from app.core.clock import ClockDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.users import service
from app.modules.users.preferences_repository import PreferencesRepoDep
from app.modules.users.schemas import Preferences, PreferencesRead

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
