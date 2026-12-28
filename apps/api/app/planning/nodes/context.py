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
from app.modules.feedback.schemas import MAX_LISTED
from app.modules.feedback.signals import signals_from
from app.modules.itinerary.schemas import ItineraryVersion
from app.modules.trips.options import Pace
from app.modules.trips.schemas import Trip
from app.modules.trips.service import to_trip
from app.planning.deps import PlanDeps, step
from app.planning.rules import PACE_RULES
from app.planning.state import (
    PlanContext,
    PlannedDay,
    PlannedStop,
    PlanState,
    Regeneration,
    SearchArea,
)
from app.planning.workflow import PlanningFailed

logger = logging.getLogger(__name__)

NODE = "load_context"
TRIP_INVALID = "This trip can't be planned as saved. Check its details and try again."
VERSION_GONE = "The plan to change is no longer there. Open the trip and try again."
COVERAGE_INSUFFICIENT = "There isn't enough map data around this destination to plan a trip yet."


async def load_context(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    regenerate = deps.job.regenerate
    async with step(deps, NODE, "Reading your trip"):
        context = await read_context(deps)
        regeneration = await read_regeneration(deps, context) if regenerate else None
    if regeneration is not None and regeneration.modifier is not None:
        context = modified(context, regeneration.modifier)
    days = len(context.dates)
    if regeneration is not None:
        targets = regeneration.targets
        what = f"day {targets[0]}" if len(targets) == 1 else "your trip"
        message = f"Planning {what} again in {context.destination}"
        data: dict[str, object] = {"days": days, "tier": context.tier, "targets": targets}
        if regeneration.modifier:
            data["modifier"] = regeneration.modifier
    else:
        message = f"Planning {days} {'day' if days == 1 else 'days'} in {context.destination}"
        data = {"days": days, "tier": context.tier}
    await deps.job.progress.node("completed", NODE, message, data)
    update: PlanState = {"context": context}
    if regeneration is not None:
        update["regeneration"] = regeneration
    return update


async def read_regeneration(deps: PlanDeps, context: PlanContext) -> Regeneration:
    """The version a regeneration starts from, as a draft (T-205, PLAN-09)."""
    spec = deps.job.regenerate
    assert spec is not None
    doc = await deps.services.versions.get(user_id=deps.job.user_id, version_id=spec.version_id)
    if doc is None or doc.get("trip_id") != deps.job.trip_id:
        raise PlanningFailed("version_not_found", VERSION_GONE)
    version = ItineraryVersion.model_validate({k: v for k, v in doc.items() if k != "_id"})
    asked = list(spec.days) if spec.days else [spec.day] if spec.day is not None else None
    if len(version.days) != len(context.dates) or (
        asked is not None and not all(1 <= d <= len(version.days) for d in asked)
    ):
        raise PlanningFailed("trip_invalid", TRIP_INVALID)
    targets = sorted(set(asked)) if asked is not None else [d.day for d in version.days]
    draft = [
        PlannedDay(
            day=d.day,
            title=d.title.value or f"Day {d.day}",
            slots=[
                PlannedStop(
                    slot=s.slot,
                    place_id=s.place.id,
                    start=s.start,
                    why_tag=s.why.tag,
                    why=s.why.value or "",
                    why_from="model" if s.why.source.type == "llm_generated" else "template",
                )
                for s in d.slots
            ],
            attempt=1,
        )
        for d in version.days
    ]
    pins = {
        day: [p for p in draft[day - 1].slots if _pinned(version, day, p.place_id)]
        for day in targets
    }
    return Regeneration(
        version_id=spec.version_id,
        version=version.version,
        targets=targets,
        draft=draft,
        days=version.days,
        issues=version.issues,
        pins={day: stops for day, stops in pins.items() if stops},
        modifier=spec.modifier,
        note=spec.note,
    )


PACES: list[Pace] = ["relaxed", "balanced", "packed"]


def modified(context: PlanContext, modifier: str) -> PlanContext:
    """T-206: "more relaxed" and "more attractions" move the pace one step, with its
    limits (§10.3). "Cheaper" changes what is offered first (app/planning/prompt.py)
    and never the stay tier (§10.4)."""
    step = {"more_relaxed": -1, "more_attractions": 1}.get(modifier, 0)
    pace = PACES[min(max(PACES.index(context.pace) + step, 0), len(PACES) - 1)]
    return context.model_copy(update={"pace": pace, "rules": PACE_RULES[pace]})


def _pinned(version: ItineraryVersion, day: int, place_id: str) -> bool:
    return any(s.pinned and s.place.id == place_id for s in version.days[day - 1].slots)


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
        country=place.country,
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
        cost_assumptions=(
            trip.cost_assumptions.model_dump() if trip.cost_assumptions is not None else None
        ),
        **(await read_signals(deps)),
    )


async def read_signals(deps: PlanDeps) -> dict[str, list[str]]:
    """PERS-02 (T-307): the kinds of place the user's stop ratings agree on."""
    ratings = deps.services.feedback
    if ratings is None:
        return {}
    found = await ratings.find(
        user_id=deps.job.user_id, trip_id=None, target_type="activity", limit=MAX_LISTED
    )
    signals = signals_from(found)
    return {"more_of": signals.more_of, "less_of": signals.less_of}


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
