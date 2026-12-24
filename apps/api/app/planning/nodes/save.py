"""Save version (§10.2, T-125, BUD-01–03, BUD-07, ITIN-10) → `saved`.

Asks OSRM for each day's route line (the adapter falls back to straight segments,
labelled approximate: MAP-06), builds the itinerary version from the state
(app/planning/version.py), stores it and points the trip at it (§11.3). Status is
`proposed`, or `needs_review` while a critical issue is open (PLAN-08). The candidates
are kept for the trip as ready replacements (T-204).

Idempotent per job (§17): if the worker dies after the version is stored but before
this step's checkpoint is, arq runs the job again, the graph repeats this step, and
the repository returns the version already stored for the job. Human review (T-130)
will interrupt after this node.
"""

from datetime import datetime
from typing import cast

from langgraph.runtime import Runtime

from app.core.db import Document
from app.integrations.routing import Point, Route
from app.modules.itinerary.schemas import CandidatePool, VersionStatus
from app.planning.deps import PlanDeps, Routing, step
from app.planning.state import PlanState, Saved
from app.planning.version import alternatives, build_version

NODE = "save_version"


async def save_version(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    services, job = deps.services, deps.job
    async with step(deps, NODE, "Calculating budget and routes"):
        routes = await day_routes(state, services.routing)
        now = services.clock()

        def document(number: int) -> Document:
            version = build_version(
                state,
                job_id=job.job_id,
                user_id=job.user_id,
                number=number,
                routes=routes,
                now=now,
            )
            return stored(version.model_dump(mode="json", by_alias=True), now)

        saved = await services.versions.save_generated(
            user_id=job.user_id, trip_id=job.trip_id, job_id=job.job_id, build=document
        )
        await services.trips.set_current_version(
            user_id=job.user_id, trip_id=job.trip_id, version_id=saved.version_id, now=now
        )
        pool = CandidatePool(
            trip_id=job.trip_id,
            user_id=job.user_id,
            job_id=job.job_id,
            places=alternatives(state),
            meals={meal: price for meal, price in state["costs"].meals.items()},
            saved_at=now,
        )
        await services.versions.save_candidates(
            user_id=job.user_id,
            trip_id=job.trip_id,
            pool={**pool.model_dump(mode="json"), "saved_at": now},
        )
    severities = [f.severity for f in state["issues"].findings]
    await job.progress.node(
        "completed",
        NODE,
        "Itinerary ready for review",  # the planning screen's wording (§S6)
        {
            "version_id": saved.version_id,
            "version": saved.version,
            "status": saved.status,
            "critical": severities.count("critical"),
            "warnings": severities.count("warning"),
        },
    )
    status = cast(VersionStatus, saved.status)  # as stored, from the validated version
    return {"saved": Saved(version_id=saved.version_id, version=saved.version, status=status)}


async def day_routes(state: PlanState, routing: Routing) -> dict[int, Route]:
    """Each day's line through its stops in order; none for a day with under two."""
    candidates = state["candidates"]
    places = {c.id: c for c in [*candidates.attractions, *candidates.food]}
    routes = {}
    for day in state["draft"].days:
        points = [Point(lat=places[s.place_id].lat, lon=places[s.place_id].lon) for s in day.slots]
        if len(points) >= 2:
            routes[day.day] = await routing.route(points)
    return routes


def stored(doc: Document, now: datetime) -> Document:
    """The JSON shape, with `created_at` kept a date-time so MongoDB can sort on it."""
    return {**doc, "created_at": now}
