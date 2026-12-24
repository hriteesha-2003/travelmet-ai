"""Rules for /users/me (PREF-02, §16.2)."""

from datetime import datetime

from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.users.preferences_repository import PreferencesRepository
from app.modules.users.schemas import Preferences, PreferencesRead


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
