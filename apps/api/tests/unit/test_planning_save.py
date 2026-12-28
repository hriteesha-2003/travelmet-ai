"""Save version (T-125, §10.2, §11.4, BUD-01–03, BUD-07, ITIN-10), through the real graph.

The T-125 check: a retry does not duplicate a version (§17). The repository's own
rule (one version per job, under concurrent writers) runs against MongoDB in
tests/integration/test_versions_mongodb.py.
"""

import asyncio
from contextlib import suppress
from datetime import date
from decimal import Decimal
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.core.provenance import Fact, SourceRef, unavailable
from app.integrations.base import Unavailable
from app.integrations.routing import Leg, Sourced
from app.integrations.weather import DayWeather, Weather
from app.integrations.wiki import About
from app.integrations.wiki import Description as WikiDescription
from app.integrations.wiki import Photo as WikiPhoto
from app.modules.itinerary.schemas import CandidatePool, ItineraryVersion
from app.planning.checkpointer import state_serializer
from app.planning.graph import GraphWorkflow, build_graph
from app.planning.nodes.save import NODE
from app.planning.notes import day_notes
from app.planning.state import PlanState
from app.planning.version import build_version
from app.planning.workflow import WorkflowResult
from tests.unit.planning_fakes import (
    NOW,
    FakePlaces,
    FakePlanner,
    FakeRates,
    FakeRouting,
    FakeVersions,
    World,
    enough_places,
    place,
    places_result,
    trip_doc,
)
from tests.unit.test_planning_revisions import without_day_3

HAWA, AMBER = "osm:node/542886858", "osm:relation/2591473"
MAP_ONLY = {"slug": None, "tier": "map_only", "name": "Udaipur", "lat": 24.58, "lon": 73.71}


def memory() -> InMemorySaver:
    return InMemorySaver(serde=state_serializer())


def run(world: World, saver: InMemorySaver | None = None, worker_try: int = 1) -> WorkflowResult:
    workflow = GraphWorkflow(world.services(), saver or memory())
    return asyncio.run(workflow.run(world.job(worker_try)))


def finished(world: World) -> PlanState:
    """The state the graph ends with, for building variants of the version."""
    saver = memory()
    run(world, saver)
    config: RunnableConfig = {"configurable": {"thread_id": world.thread_id}}
    values: Any = asyncio.run(build_graph().compile(checkpointer=saver).aget_state(config)).values
    return values  # type: ignore[no-any-return]


def rebuilt(state: PlanState, **changes: Any) -> ItineraryVersion:
    changed = cast(PlanState, {**state, **changes})
    return build_version(changed, job_id="j", user_id="u", number=1, routes={}, now=NOW)


# --- The T-125 check: a retry does not duplicate a version (§17) -------------------------


def test_a_save_repeated_after_a_crash_keeps_one_version() -> None:
    """The worker dies after the version is stored, before the step's checkpoint is.
    arq runs the job again; the graph repeats only the save, which finds the version."""
    world, saver = World(), memory()
    world.versions.hold = asyncio.Event()

    async def die_after_the_insert() -> None:
        task = asyncio.create_task(GraphWorkflow(world.services(), saver).run(world.job()))
        async with asyncio.timeout(10):
            await world.versions.inserted.wait()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(die_after_the_insert())
    assert len(world.versions.docs) == 1 and world.trip["current_version_id"] is None
    world.versions.hold = None

    result = run(world, saver, worker_try=2)

    (doc,) = world.versions.docs
    assert result.version_id == doc["_id"] == world.trip["current_version_id"]
    assert world.versions.calls == 2  # the save ran again, and found the job's version
    assert len(world.planner.requests) == 1  # nothing before it ran again
    assert len(world.places.calls) == 1


def test_a_finished_run_read_again_saves_nothing() -> None:
    world, saver = World(), memory()
    first = run(world, saver)

    again = run(world, saver, worker_try=2)  # e.g. the worker stopped before recording it

    assert again == first
    assert world.versions.calls == 1 and len(world.versions.docs) == 1


def test_each_generation_job_gets_the_next_version() -> None:
    versions = FakeVersions()
    first = World(versions=versions)
    second = World(versions=versions, trip=first.trip, job_id="6b2a6f81c31166ece3d7cf99")
    second.thread_id = "job-thread-2"

    one, two = run(first), run(second)

    assert [d["version"] for d in versions.docs] == [1, 2]
    assert [d["generation"]["job_id"] for d in versions.docs] == [first.job_id, second.job_id]
    assert (one.version_id, two.version_id) == (versions.docs[0]["_id"], versions.docs[1]["_id"])
    assert first.trip["current_version_id"] == two.version_id  # the newest (§11.3)


# --- What is saved ------------------------------------------------------------------------


def test_a_clean_plan_is_saved_as_proposed() -> None:
    world = World()
    result = run(world)
    version = world.versions.only()

    assert version.status == "proposed"
    assert version.version == 1 and version.created_from == "generation"
    assert (version.trip_id, version.user_id) == (str(world.trip["_id"]), world.trip["user_id"])
    assert version.generation is not None
    assert version.generation.model_dump() == {
        "job_id": world.job_id,
        "provider": "fake",
        "model": "fake-planner",
        "attempts": 1,
    }
    assert [d.date for d in version.days] == [
        date(2027, 1, 14),
        date(2027, 1, 15),
        date(2027, 1, 16),
    ]
    assert all(i.severity == "info" for i in version.issues)  # hours not verified
    assert version.fx is None  # an INR trip in an INR city: nothing converted
    started, done = world.progress.of(NODE)
    assert (started.event, started.message) == ("started", "Calculating budget and routes")
    assert (done.event, done.message) == ("completed", "Itinerary ready for review")
    assert done.data == {
        "version_id": result.version_id,
        "version": 1,
        "status": "proposed",
        "critical": 0,
        "warnings": 0,
    }


def test_each_stop_carries_its_facts_with_their_sources() -> None:
    world = World()
    run(world)
    day = world.versions.only().days[0]

    ids = [a.id for a in day.slots]
    assert ids == ["act_d1s1", "act_d1s2", "act_d1s3", "act_d1s4"]
    hawa, lunch, amber, dinner = day.slots
    assert (hawa.place.id, hawa.start, hawa.slot) == (HAWA, "09:30", "morning")
    assert hawa.place.name.value == "Hawa Mahal" and hawa.place.name.source.type == "osm"
    assert hawa.duration_min.value == 120 and hawa.duration_min.source.type == "curated"
    # Per person: the sight's entry fee, and each meal's price for its slot (cost index).
    assert hawa.cost.value is not None and hawa.cost.source.type == "cost_index"
    assert lunch.cost.value is not None and lunch.cost.value.typical_minor == 60_000
    assert dinner.cost.value is not None and dinner.cost.source.type == "cost_index"
    assert hawa.why.source.type == "llm_generated" and hawa.why.tag == "history"
    assert day.title.source.name == "Planner (fake fake-planner)"
    # Legs from the day's road table: walked, so minutes are derived from distance.
    assert hawa.leg_from_previous is None
    leg = amber.leg_from_previous
    assert leg is not None and leg.mode == "walk"
    assert leg.km.source.name == "OSRM" and leg.min.source.type == "derived"
    assert leg.min.source.inputs == [leg.km.source]
    assert hawa.links[0].label == "OpenStreetMap"
    assert hawa.links[0].url == "https://www.openstreetmap.org/node/542886858"
    # T-306: what kind of place, so a rating can say what it was about (PERS-01).
    kinds = {c.id: c.kind for c in [*finished(world)["candidates"].attractions,
                                    *finished(world)["candidates"].food]}  # fmt: skip
    assert all(stop.place.kind == kinds[stop.place.id] for stop in day.slots)
    assert hawa.place.kind is not None


def test_the_budget_has_every_line_with_its_source() -> None:
    world = World()
    run(world)
    budget = world.versions.only().budget

    assert budget is not None and budget.currency == "INR"
    lines = {line.category: line for line in budget.lines}
    assert list(lines) == ["stay", "food", "transport", "activities", "buffer"]
    known = [line.amount.value for line in budget.lines if line.amount.value is not None]
    assert budget.typical_minor == sum(m.typical_minor for m in known)
    assert budget.low_minor <= budget.typical_minor <= budget.high_minor
    # BUD-02: per person, remaining, utilisation, against the trip's INR 40,000.
    assert budget.per_person_minor == budget.typical_minor // 2
    assert budget.remaining_minor == 4_000_000 - budget.typical_minor
    assert budget.utilisation == round(budget.typical_minor / 4_000_000, 4)
    # BUD-03: each line's source is the §8.5 formula, from the cost index.
    stay = lines["stay"].amount
    assert stay.source.type == "derived" and "nightly rate" in stay.source.name
    assert [s.type for s in stay.source.inputs] == ["cost_index"]
    # BUD-07: what is unknown is counted (breakfast's price; fees of filler sights).
    assert lines["food"].unknown_items == 1
    assert budget.unknown_items == sum(line.unknown_items for line in budget.lines)
    # Every leg is walked: transport is known to be free.
    assert lines["transport"].amount.value is not None
    assert lines["transport"].amount.value.typical_minor == 0


def test_a_line_with_no_price_at_all_is_unavailable() -> None:
    state = finished(World())
    costs = state["costs"]
    missing = Fact[Any](value=None, source=unavailable("Jaipur cost index", "no_fee_data"))
    no_fees = costs.model_copy(
        update={
            "fees": [
                f.model_copy(update={"domestic": missing, "foreign": missing}) for f in costs.fees
            ]
        }
    )
    budget = rebuilt(state, costs=no_fees).budget

    assert budget is not None
    (activities,) = [line for line in budget.lines if line.category == "activities"]
    assert activities.amount.value is None
    assert activities.amount.source.reason == "no_price_data"
    assert activities.unknown_items == 6  # two sights a day, none priced


def test_a_trip_in_another_currency_is_converted_at_the_stored_rate() -> None:
    world = World(trip=trip_doc(budget={"amount_minor": 50_000, "currency": "USD"}))
    run(world)
    version = world.versions.only()

    assert version.fx is not None
    assert (version.fx.from_, version.fx.to, version.fx.rate) == ("INR", "USD", Decimal("0.01198"))
    assert version.fx.rate_date == date(2026, 12, 21)
    budget = version.budget
    assert budget is not None and budget.currency == "USD"
    assert budget.remaining_minor == 50_000 - budget.typical_minor
    stay = next(line for line in budget.lines if line.category == "stay").amount
    assert stay.value is not None and stay.value.currency == "USD"
    assert "Frankfurter" in [s.name for s in stay.source.inputs]
    # Each line is converted on its own; the totals are their sum, so the breakdown
    # the Budget view shows adds up to the total it shows (T-129).
    known = [line.amount.value for line in budget.lines if line.amount.value is not None]
    for part in ("low_minor", "typical_minor", "high_minor"):
        assert getattr(budget, part) == sum(getattr(m, part) for m in known), part


def test_with_no_rate_the_budget_stays_in_local_currency() -> None:
    """§17 "FX unavailable": local currency, and "conversion unavailable"."""
    down = Unavailable("frankfurter", "provider_timeout", "No answer.")
    trip = trip_doc(budget={"amount_minor": 50_000, "currency": "USD"})
    world = World(trip=trip, rates=FakeRates(down))
    run(world)
    version = world.versions.only()

    assert version.fx is not None and version.fx.rate is None
    assert version.fx.source.reason == "provider_timeout"
    budget = version.budget
    assert budget is not None and budget.currency == "INR"
    assert budget.remaining_minor is None and budget.utilisation is None


def test_a_map_only_trip_is_saved_without_a_budget() -> None:
    """§8.7: planned without prices; the budget "cannot estimate"."""
    world = World(trip=trip_doc(destination={**MAP_ONLY}))
    run(world)
    version = world.versions.only()

    assert version.budget is None and version.fx is None
    costs = [a.cost for d in version.days for a in d.slots]
    assert costs and all(c.value is None and c.source.status == "unavailable" for c in costs)


def test_a_plan_with_a_critical_issue_is_saved_for_review() -> None:
    """PLAN-08: after the revisions, never a clean success."""
    weekdays = [
        p.model_copy(update={"tags": {**p.tags, "opening_hours": "Mo-Fr 09:00-18:00"}})
        if p.category == "attraction"
        else p
        for p in enough_places()
    ]
    world = World(places=FakePlaces(places_result(weekdays)))
    run(world)
    version = world.versions.only()

    assert version.status == "needs_review"
    assert version.generation is not None and version.generation.attempts == 3
    critical = [i for i in version.issues if i.severity == "critical"]
    assert critical and {(i.check, i.day) for i in critical} == {("opening_hours", 3)}
    done = world.progress.of(NODE)[-1]
    assert done.data is not None and done.data["status"] == "needs_review"


def test_a_day_the_plan_lacks_is_kept_empty_and_flagged() -> None:
    world = World(planner=FakePlanner(without_day_3, *["x"] * 4))
    run(world)
    version = world.versions.only()

    assert [len(d.slots) for d in version.days] == [4, 4, 0]
    empty = version.days[2]
    assert (empty.title.value, empty.title.source.type) == ("Day 3", "derived")
    assert empty.route is None and empty.date == date(2027, 1, 16)
    assert version.status == "needs_review"
    assert ("consistency", 3) in {(i.check, i.day) for i in version.issues}


# --- Routes and notes -----------------------------------------------------------------------


def test_each_day_has_its_route_line() -> None:
    world = World()
    run(world)
    days = world.versions.only().days

    assert len(world.routing.route_calls) == 3  # one per day, through its stops in order
    for day, points in zip(days, world.routing.route_calls, strict=True):
        assert [(p.lon, p.lat) for p in points] == [(a.place.lon, a.place.lat) for a in day.slots]
        assert day.route is not None and not day.route.approximate
        assert day.route.source.name == "OSRM"


def test_without_routing_the_lines_and_times_are_labelled_estimates() -> None:
    """§10.2, MAP-06: dashed straight lines, labelled approximate."""
    world = World(routing=FakeRouting(down=True))
    run(world)
    day = world.versions.only().days[0]

    assert day.route is not None and day.route.approximate
    assert day.route.source.reason == "routing_unavailable"
    note = "Some travel times today are estimates: no road route was available"
    assert note in [n.value for n in day.notes]


def leg(mode: str, km: float, source: SourceRef | None = None) -> Leg:
    source = source or SourceRef(type="api_live", name="OSRM", status="verified")
    return Leg(mode=mode, km=Sourced(value=km, source=source), min=Sourced(value=5, source=source))  # type: ignore[arg-type]


def weather(rain: int, status: str) -> DayWeather:
    source = SourceRef(type="api_live", name="Open-Meteo", status=status)  # type: ignore[arg-type]
    value = Weather(
        t_max_c=24, t_min_c=9, rain_prob=rain, precipitation_mm=None, code=None, summary=None
    )
    return DayWeather(date=date(2027, 1, 14), value=value, source=source)


def test_day_notes_come_from_data_by_template() -> None:
    """ITIN-10: walking distance, rain probability, early start."""
    notes = day_notes(
        ["08:30", "11:00"],
        [leg("walk", 1.4), leg("taxi", 6.0), leg("walk", 1.3)],
        approximate=False,
        weather=weather(60, "forecast"),
    )

    assert [n.value for n in notes] == [
        "About 2.5 km of walking today",
        "Rain is likely: a 60% chance in the forecast",
        "Early start: the first stop is at 08:30",
    ]
    assert all(n.source.type == "derived" for n in notes)
    assert [s.name for s in notes[0].source.inputs] == ["OSRM"]
    assert [s.name for s in notes[1].source.inputs] == ["Open-Meteo"]


def test_day_notes_for_typical_weather_and_a_quiet_day() -> None:
    historical = day_notes(["10:00"], [], approximate=False, weather=weather(45, "historical"))
    assert [n.value for n in historical] == ["It rained on this date in 45% of recent years"]

    quiet = day_notes(
        ["09:30"], [leg("walk", 0.6)], approximate=False, weather=weather(39, "forecast")
    )
    assert quiet == []
    unknown = DayWeather(date=date(2027, 1, 14), value=None, source=unavailable("Open-Meteo", "x"))
    assert day_notes(["09:30"], [], approximate=False, weather=unknown) == []


def test_the_candidates_are_kept_for_the_trip_as_replacements() -> None:
    """T-204: alternatives come from the planner's candidates only (ITIN-05)."""
    world = World()
    run(world)
    trip_id = str(world.trip["_id"])
    pool = CandidatePool.model_validate(world.versions.pools[trip_id])
    state = finished(world)
    found = state["candidates"]
    assert [a.place.id for a in pool.places] == [c.id for c in [*found.attractions, *found.food]]
    assert (pool.user_id, pool.job_id) == (world.trip["user_id"], world.job_id)
    assert set(pool.meals) == {"breakfast", "lunch", "dinner"}
    for alt in pool.places:
        assert alt.why.source.type == "derived" and alt.why.tag in world.trip["interests"]
        assert (alt.fee is None) == (alt.category == "food")
        assert alt.place.name.source.type == "osm"
    kinds = [c.kind for c in [*found.attractions, *found.food]]
    assert [a.place.kind for a in pool.places] == kinds


# --- T-207: descriptions and photos (DATA-03, DATA-11) -----------------------------------


class FakeWiki:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def fame(self, qids: list[str]) -> dict[str, int]:
        return {}

    async def about(self, qid: str) -> About | None:
        self.asked.append(qid)
        text = WikiDescription(
            text=f"About {qid}.",
            source=SourceRef(
                type="wikipedia",
                name="Wikipedia",
                url="https://en.wikipedia.org/wiki/X",
                status="verified",
                licence="CC BY-SA 4.0",
                attribution="Excerpt from Wikipedia",
            ),
        )
        photo = WikiPhoto(
            url="https://upload.wikimedia.org/x.jpg",
            file_page="https://commons.wikimedia.org/wiki/File:X.jpg",
            author="Ravi K",
            licence="CC BY 4.0",
            source=SourceRef(
                type="wikimedia_commons",
                name="Wikimedia Commons",
                status="verified",
                licence="CC BY 4.0",
                attribution="Ravi K · CC BY 4.0",
            ),
        )
        return About(description=text, photo=photo)  # fmt: skip


def test_stops_linked_to_wikidata_get_a_description_and_photo() -> None:
    linked = [
        place("osm:relation/2591473", "Amber Fort", "fort", tags={"wikidata": "Q1092538"}),
        place("osm:node/542886858", "Hawa Mahal", "palace", tags={"wikidata": "Q1061309"}),
        *[p for p in enough_places() if p.id not in {"osm:relation/2591473", "osm:node/542886858"}],
    ]
    world = World(places=FakePlaces(places_result(linked)), wiki=FakeWiki())
    run(world)
    stops = [s for d in world.versions.only().days for s in d.slots]
    described = [s for s in stops if s.description is not None]
    assert described, "a linked stop should be described"
    for s in stops:
        linked_here = s.place.id in {"osm:relation/2591473", "osm:node/542886858"}
        assert (s.description is not None) == linked_here
        assert (s.photo is not None) == linked_here
    assert set(world.wiki.asked) <= {"Q1092538", "Q1061309"}  # chosen stops only


def test_without_wiki_data_stops_have_no_description() -> None:
    world = World()
    run(world)
    assert all(s.description is None and s.photo is None
               for d in world.versions.only().days for s in d.slots)  # fmt: skip
