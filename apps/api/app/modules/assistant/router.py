"""HTTP routes for the trip assistant (§12.2, ASST), mounted under /api/v1."""

from fastapi import APIRouter, status

from app.core.clock import ClockDep
from app.core.config import SettingsDep
from app.core.rate_limit import RateLimiterDep
from app.modules.assistant import service
from app.modules.assistant.repository import ConversationRepoDep
from app.modules.assistant.schemas import Conversation, MessageAccepted, SendMessage
from app.modules.auth.dependencies import CurrentUserDep
from app.modules.destinations.repository import DestinationRepoDep
from app.modules.itinerary.repository import VersionRepoDep
from app.modules.itinerary.schemas import VersionRead
from app.modules.jobs.events import EventStoreDep
from app.modules.jobs.queue import AssistantQueueDep
from app.modules.jobs.repository import JobRepoDep
from app.modules.trips.repository import TripRepoDep

router = APIRouter(tags=["assistant"])


@router.get("/trips/{trip_id}/assistant/messages")
async def get_messages(
    trip_id: str, user: CurrentUserDep, trips: TripRepoDep, conversations: ConversationRepoDep
) -> Conversation:
    """The trip's assistant chat, oldest first (ASST-06). 404 `trip_not_found` if the
    trip doesn't exist or isn't yours."""
    return await service.history(trips, conversations, user_id=user.id, trip_id=trip_id)


@router.post("/trips/{trip_id}/assistant/messages", status_code=status.HTTP_202_ACCEPTED)
async def send_message(
    trip_id: str,
    body: SendMessage,
    user: CurrentUserDep,
    trips: TripRepoDep,
    conversations: ConversationRepoDep,
    jobs: JobRepoDep,
    queue: AssistantQueueDep,
    limiter: RateLimiterDep,
    events: EventStoreDep,
    settings: SettingsDep,
    clock: ClockDep,
) -> MessageAccepted:
    """Ask the trip assistant (ASST-01, ASST-02). Returns at once with the question as
    saved and the job writing the answer: stream `GET /jobs/{job_id}/events` for
    `assistant.delta` pieces, then `job.succeeded` with the reply's message id.

    404 `trip_not_found`, 409 `job_active` (details: the job's id and type), 429
    `rate_limited` with `Retry-After` past CHAT_LIMIT questions an hour (PLAT-09),
    403 `demo_read_only`, 503 `assistant_off` when model calls are off on this server,
    503 `service_unavailable` if the job queue is down."""
    return await service.send(
        trips,
        conversations,
        jobs,
        queue,
        limiter,
        events,
        user_id=user.id,
        role=user.role,
        trip_id=trip_id,
        text=body.text,
        limit=settings.chat_limit,
        window_s=settings.chat_window_s,
        now=clock(),
        live_demo=settings.demo_live_generation,
        daily_cap=settings.llm_daily_generation_cap,
    )


@router.post("/trips/{trip_id}/assistant/proposals/{proposal_id}/apply")
async def apply_proposal(
    trip_id: str,
    proposal_id: str,
    user: CurrentUserDep,
    trips: TripRepoDep,
    versions: VersionRepoDep,
    conversations: ConversationRepoDep,
    destinations: DestinationRepoDep,
    clock: ClockDep,
) -> VersionRead:
    """Make a change the assistant proposed (ASST-04): a new version of the plan, made
    and checked by the same functions as an edit by hand (§11.3). The version to review.

    404 `trip_not_found`, 404 `proposal_not_found`, 409 `proposal_stale` when the plan
    has changed since, 409 `proposal_applied` (details.version_id), 409 `job_running`
    while a plan is being made, 403 `demo_read_only`."""
    return await service.apply_proposal(
        trips,
        versions,
        conversations,
        destinations,
        user_id=user.id,
        role=user.role,
        trip_id=trip_id,
        proposal_id=proposal_id,
        now=clock(),
    )
