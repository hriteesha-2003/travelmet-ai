"""Version history (S12, ITIN-06, T-209): each version with what it changed, and restore.

**What changed** is worked out in code from the two plans, never by the model. It
compares a version with the one it came from: `derived_from` for an edit, restore,
regeneration or assistant change, otherwise the version numbered just before it.
- A day has changed when its stops, their order or their start times differ.
- A stop is added when its place is in this version and not in that one, and removed
  the other way round; a place moved between days is neither.
- The cost change is the difference of the two typical totals, when both have one in
  the same currency.

**Restore** copies an earlier version's days, budget, issues and exchange rate exactly
into a new version (§11.3 via `apply_change`): nothing is planned, priced or checked
again. The new version is `proposed` (or `needs_review` with a critical issue) and goes
to review like any other.
"""

from collections import Counter
from datetime import datetime
from typing import Any

from app.core.db import Document
from app.modules.auth.tokens import Role
from app.modules.itinerary.changes import CONTENT, apply_change
from app.modules.itinerary.repository import VersionRepository
from app.modules.itinerary.schemas import (
    DerivedFrom,
    IssueCounts,
    VersionChanges,
    VersionRead,
    VersionSummary,
)
from app.modules.trips.repository import TripRepository


def _days(doc: Document) -> dict[int, tuple[tuple[str, str], ...]]:
    """Each day's stops in order, as (place id, start time)."""
    return {
        day["day"]: tuple(
            (str(s.get("place", {}).get("id")), str(s.get("start"))) for s in day.get("slots", [])
        )
        for day in doc.get("days", [])
    }


def _places(doc: Document) -> Counter[str]:
    return Counter(place for stops in _days(doc).values() for place, _ in stops)


def _typical(doc: Document) -> tuple[int, str] | None:
    budget = doc.get("budget") or {}
    if budget.get("typical_minor") is None or not budget.get("currency"):
        return None
    return int(budget["typical_minor"]), str(budget["currency"])


def changes(doc: Document, before: Document) -> VersionChanges:
    now, then = _days(doc), _days(before)
    days = sorted(d for d in now.keys() | then.keys() if now.get(d) != then.get(d))
    places, earlier = _places(doc), _places(before)
    cost, cost_before = _typical(doc), _typical(before)
    delta = (
        cost[0] - cost_before[0]
        if cost is not None and cost_before is not None and cost[1] == cost_before[1]
        else None
    )
    return VersionChanges(
        compared_with=before["version"],
        days_changed=days,
        stops_added=sum((places - earlier).values()),
        stops_removed=sum((earlier - places).values()),
        typical_delta_minor=delta,
    )


def summaries(docs: list[Document]) -> list[VersionSummary]:
    """The trip's versions, newest first, each with what it changed."""
    by_id = {str(d["_id"]): d for d in docs}
    by_number = {d["version"]: d for d in docs}
    out = []
    for doc in sorted(docs, key=lambda d: -d["version"]):
        derived = doc.get("derived_from")
        before = by_id.get(derived["version_id"]) if derived else by_number.get(doc["version"] - 1)
        severities = [i.get("severity") for i in doc.get("issues", [])]
        typical = _typical(doc)
        out.append(
            VersionSummary(
                id=str(doc["_id"]),
                version=doc["version"],
                status=doc["status"],
                created_from=doc.get("created_from", "generation"),
                created_at=doc.get("created_at"),
                issues=IssueCounts(
                    critical=severities.count("critical"),
                    warning=severities.count("warning"),
                    info=severities.count("info"),
                ),
                derived_from=DerivedFrom.model_validate(derived) if derived else None,
                stops=sum(_places(doc).values()),
                typical_minor=typical[0] if typical else None,
                currency=typical[1] if typical else None,
                changes=changes(doc, before) if before is not None else None,
            )
        )
    return out


def exactly(source: Document) -> dict[str, Any]:
    """The plan as it was: a restore changes nothing in it."""
    return {k: source[k] for k in CONTENT if k in source}


async def restore_version(
    versions: VersionRepository,
    trips: TripRepository,
    *,
    user_id: str,
    role: Role,
    version_id: str,
    now: datetime,
) -> VersionRead:
    """`POST /versions/{vid}/restore`: the earlier version, as a new current version.

    404 `version_not_found`, 409 `version_is_current`, 409 `job_running` while the trip
    is being planned, 403 `demo_read_only`."""
    return await apply_change(
        versions,
        trips,
        user_id=user_id,
        role=role,
        version_id=version_id,
        change="restore",
        content=exactly,
        now=now,
    )
