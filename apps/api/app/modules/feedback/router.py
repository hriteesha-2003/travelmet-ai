"""HTTP routes for ratings (§12.2, PERS-01), mounted under /api/v1."""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.clock import ClockDep
from app.modules.assistant.repository import ConversationRepoDep
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.feedback import service
from app.modules.feedback.repository import FeedbackRepoDep
from app.modules.feedback.schemas import Feedback, FeedbackList, Rate, TargetType
from app.modules.feedback.signals import SignalsRead
from app.modules.itinerary.repository import VersionRepoDep

router = APIRouter(tags=["feedback"])


@router.post("/feedback")
async def rate(
    body: Rate,
    user: CurrentUserDep,
    versions: VersionRepoDep,
    conversations: ConversationRepoDep,
    ratings: FeedbackRepoDep,
    clock: ClockDep,
) -> Feedback:
    """Thumbs up or down on a stop, a plan or an assistant reply, with an optional
    reason from its own set (PERS-01). Rating the same thing again replaces the rating.

    404 `version_not_found`, `activity_not_found` or `message_not_found` when the
    target doesn't exist or isn't yours. 403 `demo_read_only` for the demo account."""
    return await service.rate(
        versions, conversations, ratings, user_id=user.id, role=user.role, body=body, now=clock()
    )


@router.get("/feedback")
async def list_feedback(
    user: CurrentUserDep,
    ratings: FeedbackRepoDep,
    trip_id: Annotated[str | None, Query(max_length=64)] = None,
    type: Annotated[TargetType | None, Query()] = None,
) -> FeedbackList:
    """Your ratings, newest first (at most 500): of one trip with `trip_id`, of one
    kind of target with `type`."""
    return await service.list_ratings(ratings, user_id=user.id, trip_id=trip_id, target_type=type)


@router.get("/users/me/signals")
async def get_signals(user: CurrentUserDep, ratings: FeedbackRepoDep) -> SignalsRead:
    """What your stop ratings have taught new plans (PERS-02, PERS-03): kinds of place
    two or more places agree on, and the ones not learned yet."""
    return await service.learned(ratings, user_id=user.id)


@router.delete("/users/me/signals", status_code=status.HTTP_204_NO_CONTENT)
async def clear_signals(user: CurrentUserDep, ratings: FeedbackRepoDep) -> Response:
    """Forget what was learned (PERS-03): deletes your stop ratings, so new plans no
    longer use them. Ratings of plans and replies stay. 403 `demo_read_only`."""
    await service.clear_learned(ratings, user_id=user.id, role=user.role)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
