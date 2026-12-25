"""HTTP routes for the trip assistant (§12.2, ASST), mounted under /api/v1."""

from fastapi import APIRouter

from app.modules.assistant import service
from app.modules.assistant.repository import ConversationRepoDep
from app.modules.assistant.schemas import Conversation
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.trips.repository import TripRepoDep

router = APIRouter(tags=["assistant"])


@router.get("/trips/{trip_id}/assistant/messages")
async def get_messages(
    trip_id: str, user: CurrentUserDep, trips: TripRepoDep, conversations: ConversationRepoDep
) -> Conversation:
    """The trip's assistant chat, oldest first (ASST-06). 404 `trip_not_found` if the
    trip doesn't exist or isn't yours."""
    return await service.history(trips, conversations, user_id=user.id, trip_id=trip_id)
