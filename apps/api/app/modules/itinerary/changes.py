"""How a change to a plan is stored: the versioning rules of §11.3 (T-201, ITIN-06).

- An **edit** to a version still under review (`proposed`, `needs_review`) changes it
  in place, so dragging an activity doesn't add a version. The first edit of any other
  version (`approved`, `rejected`) makes a new one.
- A **restore** and an applied **assistant** proposal always make a new version.
- Edits and assistant changes apply to the trip's current version only. A restore
  copies an earlier one.
- A new version starts as `proposed`, or `needs_review` while a critical issue is open
  (§10.4). It records the version it came from. The trip points at it and goes back to
  review. Its approved version stays approved until the new one is approved.
- An edit in place carries the `revision` it was made on. If another edit landed first,
  it is refused (409 `version_changed`), never applied over the other.

Nothing here calls the LLM: an edit's budget and checks are recomputed in code
(T-202).
"""

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from app.core.db import Document
from app.core.errors import AppError
from app.core.ownership import not_found
from app.modules.auth.permissions import ensure_can_write
from app.modules.auth.tokens import Role
from app.modules.itinerary.repository import REVIEWABLE, VersionRepository
from app.modules.itinerary.schemas import VersionRead, VersionStatus
from app.modules.trips.repository import TripRepository

Change = Literal["edit", "assistant", "restore"]
# What a change may set: the plan itself. Status, numbers and owners follow the rules.
CONTENT = ("days", "budget", "issues", "fx")
# Builds the new content from the version it starts from: {days, budget, issues, fx}.
Content = Callable[[Document], Document]


def makes_new_version(change: Change, status: str) -> bool:
    """§11.3: only an edit of a version still under review is made in place."""
    return change != "edit" or status not in REVIEWABLE


def status_for(issues: list[Document]) -> VersionStatus:
    """§10.4: a critical issue keeps a version from being simply `proposed`."""
    return "needs_review" if any(i.get("severity") == "critical" for i in issues) else "proposed"


def conflict(code: str, message: str) -> AppError:
    return AppError(409, code, message)


async def apply_change(
    versions: VersionRepository,
    trips: TripRepository,
    *,
    user_id: str,
    role: Role,
    version_id: str,
    change: Change,
    content: Content,
    now: datetime,
    revision: int | None = None,
) -> VersionRead:
    """Apply `content` to a version by the rules above; the version as stored after.

    404 for another user's or a missing version. 409 `version_not_current` for an edit
    or assistant change to an older version, 409 `version_is_current` for restoring the
    current one, and 409 `version_changed` when `revision` is out of date.
    """
    ensure_can_write(role)
    source = await versions.get(user_id=user_id, version_id=version_id)
    if source is None:
        raise not_found("version")
    trip = await trips.get(user_id=user_id, trip_id=source["trip_id"])
    if trip is None:
        raise not_found("version")
    if trip.get("status") == "planning":
        raise conflict(
            "job_running", "A plan is being made for this trip. Try again when it's ready."
        )
    current = trip.get("current_version_id") == version_id
    if change == "restore" and current:
        raise conflict("version_is_current", "This is already the current version.")
    if change != "restore" and not current:
        raise conflict(
            "version_not_current", "This is an older version. Restore it first to change it."
        )

    fields = {k: v for k, v in content(source).items() if k in CONTENT}
    issues: list[Document] = fields.get("issues", source.get("issues")) or []
    status = status_for(issues)

    if not makes_new_version(change, source["status"]):
        at = source.get("revision", 0) if revision is None else revision
        edited = await versions.edit_in_place(
            user_id=user_id,
            version_id=version_id,
            revision=at,
            changes={**fields, "status": status},
            now=now,
        )
        if edited is None:
            raise conflict(
                "version_changed", "This plan changed in another tab. Reload it and try again."
            )
        return _read(edited)

    def build(number: int) -> Document:
        kept: Document = {
            k: source[k] for k in ("trip_id", "user_id", "fx", "budget") if k in source
        }
        return {
            **kept,
            "days": source["days"],
            "issues": source.get("issues", []),
            **fields,
            "version": number,
            "status": status,
            "created_from": change,
            "created_at": now,
            "updated_at": now,
            "derived_from": {"version_id": version_id, "version": source["version"]},
            "revision": 0,
        }

    saved = await versions.save_derived(user_id=user_id, trip_id=source["trip_id"], build=build)
    await trips.set_current_version(
        user_id=user_id, trip_id=source["trip_id"], version_id=saved.version_id, now=now
    )
    await trips.set_status(user_id=user_id, trip_id=source["trip_id"], status="in_review", now=now)
    stored = await versions.get(user_id=user_id, version_id=saved.version_id)
    if stored is None:  # deleted in the same instant: the trip went with it
        raise not_found("version")
    return _read(stored)


def _read(doc: Document) -> VersionRead:
    return VersionRead.model_validate(
        {**{k: v for k, v in doc.items() if k != "_id"}, "id": str(doc["_id"])}
    )
