"""The ownership pattern for user-owned data (T-103, AUTH-04, §12.1).

Rules every repository follows for trips, versions, jobs, conversations, feedback:

1. Every read, update and delete takes `user_id` and filters on it, built with
   `owned_filter`. Never look a resource up by ID alone.
2. "Doesn't exist" and "belongs to someone else" are the same answer: the
   repository returns None, and the service raises `not_found(...)` → 404.
   A 403 would confirm to a stranger that the ID exists.
3. A malformed ID is also just "not found" (no 422 that leaks ID formats).

Example (T-109 will add the real one):

    async def get(self, *, user_id: str, trip_id: str) -> TripRecord | None:
        query = owned_filter(user_id=user_id, resource_id=trip_id)
        doc = await self._trips.find_one(query) if query else None
        return _to_record(doc) if doc else None
"""

from bson import ObjectId

from app.core.db import Document
from app.core.errors import AppError


def owned_filter(*, user_id: str, resource_id: str) -> Document | None:
    """MongoDB filter for one resource owned by `user_id`; None if the ID is malformed."""
    if not user_id or not ObjectId.is_valid(resource_id):
        return None
    return {"_id": ObjectId(resource_id), "user_id": user_id}


def owner_filter(*, user_id: str) -> Document:
    """MongoDB filter for listing everything a user owns."""
    if not user_id:
        raise ValueError("user_id is required")  # a bug, never a user error
    return {"user_id": user_id}


def not_found(resource: str) -> AppError:
    """404 for a missing *or* someone else's resource, e.g. not_found("trip")."""
    return AppError(404, f"{resource}_not_found", f"This {resource} could not be found.")
