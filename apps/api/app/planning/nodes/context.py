"""Load context (§10.2): the trip, its coverage tier and pace rules → `context`.

The API validated the trip when it was saved and checked its tier before queueing
the job, so the failures here should not happen (§10.2). They are still checked:
the job runs later, in another process, from what is stored.
"""

import logging
from datetime import timedelta

from langgraph.runtime import Runtime
from pydantic import ValidationError

from app.modules.destinations.coverage import RULES
from app.modules.trips.schemas import Trip
from app.modules.trips.service import to_trip
from app.planning.deps import PlanDeps, step
from app.planning.rules import PACE_RULES
from app.planning.state import PlanContext, PlanState, SearchArea
from app.planning.workflow import PlanningFailed

logger = logging.getLogger(__name__)

NODE = "load_context"
TRIP_INVALID = "This trip can't be planned as saved. Check its details and try again."
COVERAGE_INSUFFICIENT = "There isn't enough map data around this destination to plan a trip yet."


async def load_context(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    async with step(deps, NODE, "Reading your trip"):
        context = await read_context(deps)
    days = len(context.dates)
    await deps.job.progress.node(
        "completed",
        NODE,
        f"Planning {days} {'day' if days == 1 else 'days'} in {context.destination}",
        {"days": days, "tier": context.tier},
    )
    return {"context": context}


async def read_context(deps: PlanDeps) -> PlanContext:
    services, job = deps.services, deps.job
    trip = await _trip(deps)
    dates = [trip.start_date + timedelta(days=i) for i in range(trip.days)]
    if not dates or dates[-1] != trip.end_date:
        raise _invalid(deps, "dates")
    place = trip.destination
    if not RULES[place.tier].can_generate:
        raise PlanningFailed("coverage_insufficient", COVERAGE_INSUFFICIENT)

    dataset = None
    if place.tier == "curated" and place.slug:
        dataset = await services.destinations.dataset(place.slug)
        # Gone, unreadable or no longer audited since the trip was saved: plan without
        # it, so no price rests on data that isn't (or is no longer) Curated (§8.7).
        if dataset is None or dataset.tier != "curated":
            logger.warning("dataset_missing", extra={"job_id": job.job_id, "slug": place.slug})
            dataset = None
    search = (
        SearchArea(
            lat=dataset.centre.lat, lon=dataset.centre.lon, radius_m=round(dataset.radius_km * 1000)
        )
        if dataset
        else SearchArea(lat=place.lat, lon=place.lon, radius_m=services.default_radius_m)
    )
    return PlanContext(
        trip_id=trip.id,
        destination=place.name,
        country_code=place.country_code,
        tz=place.tz,
        tier=place.tier,
        dataset_slug=dataset.slug if dataset else None,
        search=search,
        dates=dates,
        travellers=trip.travellers,
        budget_minor=trip.budget.amount_minor,
        currency=trip.budget.currency,
        style=trip.style,
        interests=trip.interests,
        pace=trip.pace,
        stay_tier=trip.stay_tier,
        transport=trip.transport,
        notes=trip.notes,
        rules=PACE_RULES[trip.pace],
        costs_available=RULES[place.tier].costs_available and dataset is not None,
    )


async def _trip(deps: PlanDeps) -> Trip:
    job = deps.job
    doc = await deps.services.trips.get(user_id=job.user_id, trip_id=job.trip_id)
    if doc is None:
        raise _invalid(deps, "trip_not_found")
    try:
        return to_trip(doc, deps.services.clock().date())
    except (ValidationError, KeyError, TypeError):
        raise _invalid(deps, "trip_unreadable") from None


def _invalid(deps: PlanDeps, reason: str) -> PlanningFailed:
    logger.warning("trip_invalid", extra={"job_id": deps.job.job_id, "reason": reason})
    return PlanningFailed("trip_invalid", TRIP_INVALID)
