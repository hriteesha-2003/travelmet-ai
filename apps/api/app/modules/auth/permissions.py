"""What each role may do (§16.2): the demo account is read-only (DISC-04, T-131).

Checked in the service layer, at the start of every service that writes, so a new
route can't forget it by calling the service. Reads need nothing: the demo account
owns its seeded trips like any user, and sees only those.
"""

from app.core.errors import AppError
from app.modules.auth.tokens import Role

# `.invalid` is reserved (RFC 2606): no one can register it, sign in with it through
# the login form, or receive mail at it. Only `POST /auth/demo` opens this account.
DEMO_EMAIL = "demo@travelmet.invalid"
DEMO_NAME = "Demo traveller"


def read_only() -> AppError:
    return AppError(
        403,
        "demo_read_only",
        "The demo is read-only. Create an account to plan your own trips.",
    )


def ensure_can_write(role: Role) -> None:
    if role == "demo":
        raise read_only()


def ensure_can_generate(role: Role, *, live_demo: bool) -> None:
    """The demo may plan only when the deployment turns live demo generation on
    (`DEMO_LIVE_GENERATION`, §20), since every visitor shares its trips."""
    if role == "demo" and not live_demo:
        raise read_only()
