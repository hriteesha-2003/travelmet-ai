"""Seeding the demo account (DISC-04, T-131): its user and its recorded trips."""

import secrets
from dataclasses import dataclass
from datetime import datetime

from app.modules.auth.passwords import hash_password
from app.modules.demo.recordings import Recording, documents
from app.modules.demo.repository import DemoRepository


@dataclass(frozen=True)
class Seeded:
    user_id: str
    trips: int


async def seed(repo: DemoRepository, recordings: list[Recording], *, now: datetime) -> Seeded:
    """The demo account with exactly these trips.

    Its password is random and thrown away: the account opens only through
    `POST /auth/demo`, and password login refuses it anyway (sessions.login).
    """
    user_id = await repo.ensure_user(
        password_hash=hash_password(secrets.token_urlsafe(32)), now=now
    )
    pairs = [documents(r, user_id=user_id) for r in recordings]
    await repo.replace_trips(
        user_id=user_id, trips=[t for t, _ in pairs], versions=[v for _, v in pairs]
    )
    return Seeded(user_id=user_id, trips=await repo.count_trips(user_id=user_id))
