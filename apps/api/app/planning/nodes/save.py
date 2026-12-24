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
from app.integrations.wiki import About
from app.modules.itinerary.schemas import (
    CandidatePool,
    DerivedFrom,
    Description,
    Issue,
    ItineraryVersion,
    Photo,
    VersionStatus,
)
from app.planning.deps import PlanDeps, Routing, Wiki, step
from app.planning.recost import TripFacts, recost_with
from app.planning.state import PlanState, Regeneration, Saved
from app.planning.version import alternatives, build_version

NODE = "save_version"


async def save_version(state: PlanState, runtime: Runtime[PlanDeps]) -> PlanState:
    deps = runtime.context
    services, job = deps.services, deps.job
    async with step(deps, NODE, "Calculating budget and routes"):
        routes = await day_routes(state, services.routing)
        abouts = await descriptions(state, services.wiki)
        now = services.clock()

        def document(number: int) -> Document:
            regen = state.get("regeneration")
            if regen is not None:
                version = regenerated(state, regen, job_id=job.job_id, user_id=job.user_id,
                                      number=number, routes=routes, now=now)  # fmt: skip
            else:
                version = build_version(
                    state,
                    job_id=job.job_id,
                    user_id=job.user_id,
                    number=number,
                    routes=routes,
                    now=now,
                )
            version = with_descriptions(version, abouts)
            return stored(version.model_dump(mode="json", by_alias=True), now)

        saved = await services.versions.save_generated(
            user_id=job.user_id, trip_id=job.trip_id, job_id=job.job_id, build=document
        )
        # T-210: a plan of every day is made from the trip as it is now, so it is no
        # longer out of date. One day planned again leaves the others as they were.
        regen = state.get("regeneration")
        everything = regen is None or len(regen.targets) == len(regen.days)
        await services.trips.set_current_version(
            user_id=job.user_id,
            trip_id=job.trip_id,
            version_id=saved.version_id,
            now=now,
            fresh=everything,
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
        if regen is not None and regen.note is not None:
            # T-212: the reviewed version made way for this one; its review says why.
            await services.versions.decide(
                user_id=job.user_id,
                version_id=regen.version_id,
                review={
                    "decision": "request_changes",
                    "note": regen.note,
                    "acknowledged_issues": False,
                    "decided_at": now,
                    "job_id": job.job_id,
                    "thread_expired": False,
                },
                now=now,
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


def regenerated(
    state: PlanState,
    regen: Regeneration,
    *,
    job_id: str,
    user_id: str,
    number: int,
    routes: dict[int, Route],
    now: datetime,
) -> ItineraryVersion:
    """PLAN-09: the version with its target days planned again: one (T-205) or all
    (T-206).

    Those days are built like any generated day. Every other day is the earlier
    version's, exactly. The budget is worked out again over all of them (app/planning/recost.py).
    The issues keep the other days' as they were, with this run's for its day and the
    trip.
    """
    draft = state["draft"]
    only = cast(PlanState, {**state, "draft": draft.model_copy(
        update={"days": [d for d in draft.days if d.day in regen.targets]})})  # fmt: skip
    built = build_version(
        only, job_id=job_id, user_id=user_id, number=number, routes=routes, now=now
    )
    days = [built.days[n - 1] if n in regen.targets else d for n, d in enumerate(regen.days, 1)]
    context = state["context"]
    trip = TripFacts(
        travellers=context.travellers,
        budget_minor=context.budget_minor,
        currency=context.currency,
        stay_tier=context.stay_tier,
        transport=context.transport,
    )
    version = built.model_copy(update={"days": days})
    budget = recost_with(version, trip, state["costs"])
    fresh = [
        i for i in built.issues
        if i.day in regen.targets or (i.day is None and i.check != "budget")
    ]  # fmt: skip
    kept = [i for i in regen.issues if i.day is not None and i.day not in regen.targets]
    issues = [*kept, *fresh]
    if budget is not None and budget.remaining_minor is not None and budget.remaining_minor < 0:
        message = "The typical cost is over the trip's budget."
        issues.append(Issue(check="budget", severity="critical", day=None, message=message))
    status: VersionStatus = (
        "needs_review" if any(i.severity == "critical" for i in issues) else "proposed"
    )
    return version.model_copy(
        update={
            "budget": budget,
            "issues": issues,
            "status": status,
            "derived_from": DerivedFrom(version_id=regen.version_id, version=regen.version),
        }
    )


async def descriptions(state: PlanState, wiki: Wiki | None) -> dict[str, About]:
    """What Wikidata, Wikipedia and Commons have on the chosen stops with a `wikidata`
    tag (T-207). A regeneration asks only about its own days. Never fails the step."""
    if wiki is None:
        return {}
    found = state["candidates"]
    places = {c.id: c for c in [*found.attractions, *found.food]}
    regen = state.get("regeneration")
    ids = {
        s.place_id
        for d in state["draft"].days
        if regen is None or d.day in regen.targets
        for s in d.slots
    }
    result = {}
    for place_id in sorted(ids):
        place = places.get(place_id)
        qid = place.tags.get("wikidata", "").strip() if place else ""
        if qid:
            about = await wiki.about(qid)
            if about is not None:
                result[place_id] = about
    return result


def with_descriptions(version: ItineraryVersion, abouts: dict[str, About]) -> ItineraryVersion:
    """The stops with their description and photo; kept days already have theirs."""
    if not abouts:
        return version
    days = []
    for day in version.days:
        slots = []
        for stop in day.slots:
            about = abouts.get(stop.place.id)
            if about is not None and stop.description is None and stop.photo is None:
                text, photo = about.description, about.photo
                stop = stop.model_copy(update={
                    "description": Description.model_validate(text.model_dump()) if text else None,
                    "photo": Photo.model_validate(photo.model_dump()) if photo else None,
                })  # fmt: skip
            slots.append(stop)
        days.append(day.model_copy(update={"slots": slots}))
    return version.model_copy(update={"days": days})


async def day_routes(state: PlanState, routing: Routing) -> dict[int, Route]:
    """Each day's line through its stops in order; none for a day with under two."""
    candidates = state["candidates"]
    places = {c.id: c for c in [*candidates.attractions, *candidates.food]}
    routes = {}
    regen = state.get("regeneration")
    for day in state["draft"].days:
        if regen is not None and day.day not in regen.targets:
            continue  # kept as it was, with its own line
        points = [Point(lat=places[s.place_id].lat, lon=places[s.place_id].lon) for s in day.slots]
        if len(points) >= 2:
            routes[day.day] = await routing.route(points)
    return routes


def stored(doc: Document, now: datetime) -> Document:
    """The JSON shape, with `created_at` kept a date-time so MongoDB can sort on it."""
    return {**doc, "created_at": now}
