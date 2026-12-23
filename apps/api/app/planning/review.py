"""Applying the user's review decision (§10.6, §11.2, PLAN-13, ITIN-02, ITIN-03, T-130).

Used by the `apply_decision` node when the graph resumes, and directly when the run's
checkpoints have expired (§10.6: "approving after that still works"), so both paths
change the same things:

- the version: `approved` or `rejected`, with the review recorded on it. Only a
  version still under review changes, and approving `needs_review` needs the
  acknowledgement (checked again here, not only by the API);
- approve: the trip's earlier approved version becomes `superseded`; the trip is
  `approved`, pointing at this version;
- reject: the trip goes back to `approved` if an earlier approved plan still stands,
  else to `draft`, ready to plan again.

Each step can be repeated: a resume job that arq runs again changes nothing twice.
"""

from typing import Literal

from app.planning.deps import Services
from app.planning.state import Outcome, ReviewDecision
from app.planning.workflow import JobContext, PlanningFailed

NOT_REVIEWABLE = PlanningFailed("version_not_reviewable", "This plan can't be reviewed now.")


async def apply_review(
    services: Services, job: JobContext, review: ReviewDecision, *, thread_expired: bool = False
) -> Outcome:
    now = services.clock()
    record = {
        "decision": review.decision,
        "note": review.note,
        "acknowledged_issues": review.acknowledged_issues,
        "decided_at": review.decided_at,
        "job_id": review.job_id,
        "thread_expired": thread_expired,
    }
    doc = await services.versions.decide(
        user_id=job.user_id, version_id=review.version_id, review=record, now=now
    )
    if doc is None or doc["trip_id"] != job.trip_id:
        raise NOT_REVIEWABLE
    trip = await services.trips.get(user_id=job.user_id, trip_id=job.trip_id)
    if trip is None:
        raise NOT_REVIEWABLE
    if review.decision == "approve":
        await services.versions.supersede_approved(
            user_id=job.user_id, trip_id=job.trip_id, keep=review.version_id, now=now
        )
        approved: str | None = review.version_id
    else:
        approved = trip.get("approved_version_id")
    trip_status: Literal["draft", "approved"] = "approved" if approved else "draft"
    await services.trips.set_review_outcome(
        user_id=job.user_id,
        trip_id=job.trip_id,
        status=trip_status,
        approved_version_id=approved,
        now=now,
    )
    return Outcome(version_status=doc["status"], trip_status=trip_status)
