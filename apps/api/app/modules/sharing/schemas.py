"""What a share link and the exports show (ITIN-07, ITIN-08, S13, T-408)."""

from datetime import date, datetime

from pydantic import BaseModel

from app.modules.itinerary.schemas import BudgetLine, Day, Fx
from app.modules.trips.options import Currency
from app.modules.trips.schemas import TripDestination

TOKEN_BYTES = 32  # 256 random bits: a link nobody can guess
TOKEN_PATTERN = r"^[A-Za-z0-9_\-]{43}$"  # secrets.token_urlsafe(32)


class ShareLink(BaseModel):
    """A trip's read-only link (ITIN-07). Both fields are null while it isn't shared."""

    token: str | None
    created_at: datetime | None


class SharedCost(BaseModel):
    """What the plan typically costs, from its own prices. Nothing about the traveller's
    budget: not the amount, what is left, or how much of it the plan uses."""

    typical_minor: int
    low_minor: int
    high_minor: int
    currency: Currency
    per_person_minor: int
    unknown_items: int
    lines: list[BudgetLine]


class SharedPlan(BaseModel):
    """A trip as its share link shows it (S13): the approved plan and nothing private.

    Built field by field, so nothing new reaches a stranger by accident. Left out: the
    traveller and every id, the trip's notes, starting point, budget and preferences,
    each stop's note, the plan's checks, history and how it was made."""

    destination: TripDestination
    start_date: date
    end_date: date
    days: int
    travellers: int
    fx: Fx | None
    plan: list[Day]
    cost: SharedCost | None
    shared_at: datetime
