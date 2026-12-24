"""T-202 check: remove a stop, change its time or note, pin it; the budget is worked
out again with no LLM call (ITIN-04, BUD-04).

The versions are the golden Jaipur fixtures, with the repository fakes of the T-201
tests. The LLM client is replaced by one that fails the test if it is called.
"""

import asyncio
import copy
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from app.core.clock import get_clock
from app.core.config import get_app_settings
from app.core.db import Document
from app.core.errors import AppError
from app.llm import base as llm_base
from app.llm.ollama import OllamaProvider
from app.modules.auth.repository import get_user_repository
from app.modules.destinations.dataset import DATA_DIR, Dataset, load_dataset
from app.modules.destinations.repository import get_destination_repo
from app.modules.itinerary import service
from app.modules.itinerary.edits import (
    NOT_RECHECKED,
    ActivityEdit,
    MoveActivity,
    RemoveActivity,
    UpdateActivity,
)
from app.modules.itinerary.repository import get_version_repo
from app.modules.itinerary.schemas import VersionRead
from app.modules.trips.repository import get_trip_repo
from app.planning.nodes.costs import cost_estimates
from app.planning.recost import EDITED
from tests.unit.test_generation_api import ALICE, SETTINGS, FakeUsers, auth, error_code
from tests.unit.test_versioning import ASHA, NOW, FakeTrips, FakeVersions

JAIPUR = load_dataset(DATA_DIR / "jaipur.yaml")
TRIP: Document = {
    "travellers": 2,
    "budget": {"amount_minor": 5000000, "currency": "INR"},
    "stay_tier": "mid_range",
    "transport": "mixed",
    "destination": {"slug": "jaipur"},
}


class FakeDatasets:
    async def dataset(self, slug: str) -> Dataset | None:
        return JAIPUR if slug == "jaipur" else None


@pytest.fixture(autouse=True)
def no_llm_or_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Any LLM call or HTTP request fails the test (BUD-04: no LLM call)."""

    async def called(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("an edit reached the LLM or the network")

    monkeypatch.setattr(llm_base, "post_json", called)
    monkeypatch.setattr(OllamaProvider, "generate_structured", called)
    monkeypatch.setattr(httpx.AsyncClient, "send", called)
    yield


@pytest.fixture
def versions() -> FakeVersions:
    return FakeVersions()


@pytest.fixture
def trips() -> FakeTrips:
    fake = FakeTrips()
    fake.trip |= TRIP
    return fake


def add(versions: FakeVersions, trips: FakeTrips, status: str = "proposed") -> str:
    vid = versions.add(status=status)
    trips.trip["current_version_id"] = vid
    return vid


def edit(
    versions: FakeVersions, trips: FakeTrips, vid: str, activity: str, body: ActivityEdit,
    role: str = "user", user: str = ASHA,
) -> VersionRead:  # fmt: skip
    return asyncio.run(
        service.edit_activity(
            versions,  # type: ignore[arg-type]
            trips,  # type: ignore[arg-type]
            FakeDatasets(),  # type: ignore[arg-type]
            user_id=user,
            role=role,  # type: ignore[arg-type]
            version_id=vid,
            activity_id=activity,
            edit=body,
            now=NOW,
        )
    )


def read(versions: FakeVersions, vid: str) -> VersionRead:
    doc = {k: v for k, v in versions.docs[vid].items() if k != "_id"}
    return VersionRead.model_validate({**doc, "id": vid})


def stops(read: VersionRead, day: int = 0) -> list[str]:
    return [s.id for s in read.days[day].slots]


def line(read: VersionRead, category: str) -> int:
    assert read.budget is not None
    found = next(x for x in read.budget.lines if x.category == category)
    assert found.amount.value is not None
    return found.amount.value.typical_minor


def test_removing_a_stop_takes_it_out_and_lowers_the_budget(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    before = read(versions, vid)
    after = edit(versions, trips, vid, "act_01", RemoveActivity(action="remove", revision=0))
    assert "act_01" not in stops(after)
    assert after.version == 1 and versions.docs[vid]["revision"] == 1  # in place (§11.3)
    assert line(after, "activities") == line(before, "activities") - 50000 * 2
    assert after.budget is not None and before.budget is not None
    assert after.budget.typical_minor < before.budget.typical_minor
    first = after.days[0].slots[0]
    assert first.leg_from_previous is None  # the new first stop has no leg


def test_a_stop_with_a_new_previous_stop_gets_a_straight_line_leg(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    body = UpdateActivity(action="update", start="19:00", revision=0)
    after = edit(versions, trips, vid, "act_01", body)  # now after act_02
    assert stops(after) == ["act_02", "act_01"]
    assert after.days[0].slots[0].leg_from_previous is None
    moved = after.days[0].slots[1].leg_from_previous
    assert moved is not None and moved.km.value is not None and moved.km.value > 0
    assert EDITED in str(moved.km.source.model_dump())
    route = after.days[0].route
    assert route is not None and route.approximate  # drawn straight, dashed (MAP-06)
    assert line(after, "transport") > 0


def test_a_new_time_moves_the_stop_to_its_slot_and_keeps_the_day_in_order(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    after = edit(versions, trips, vid, "act_01",
                 UpdateActivity(action="update", start="19:00", revision=0))  # fmt: skip
    moved = next(s for s in after.days[0].slots if s.id == "act_01")
    assert moved.start == "19:00" and moved.slot == "evening"
    assert [s.start for s in after.days[0].slots] == sorted(s.start for s in after.days[0].slots)


def test_a_note_and_a_pin_are_kept_and_a_blank_note_clears_it(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    body = UpdateActivity(action="update", note="  Book tickets online ", pinned=True, revision=0)
    after = edit(versions, trips, vid, "act_01", body)
    stop = after.days[0].slots[0]
    assert stop.note == "Book tickets online" and stop.pinned
    cleared = edit(versions, trips, vid, "act_01",
                   UpdateActivity(action="update", note="", revision=1))  # fmt: skip
    assert cleared.days[0].slots[0].note is None and cleared.days[0].slots[0].pinned


def test_an_edit_says_which_checks_were_not_run_again(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    after = edit(
        versions, trips, vid, "act_01", UpdateActivity(action="update", pinned=True, revision=0)
    )
    again = edit(
        versions, trips, vid, "act_01", UpdateActivity(action="update", pinned=False, revision=1)
    )
    assert [i.message for i in after.issues].count(NOT_RECHECKED) == 1
    assert [i.message for i in again.issues].count(NOT_RECHECKED) == 1


def test_going_over_budget_after_an_edit_is_a_critical_issue(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    trips.trip["budget"] = {"amount_minor": 1000000, "currency": "INR"}
    vid = add(versions, trips)
    after = edit(
        versions, trips, vid, "act_01", UpdateActivity(action="update", pinned=True, revision=0)
    )
    assert any(i.check == "budget" and i.severity == "critical" for i in after.issues)
    assert after.status == "needs_review"


def test_editing_an_approved_version_makes_a_new_one(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips, "approved")
    after = edit(versions, trips, vid, "act_01", RemoveActivity(action="remove", revision=0))
    assert after.version == 2 and "act_01" not in stops(after)
    assert "act_01" in [s["id"] for s in versions.docs[vid]["days"][0]["slots"]]


@pytest.mark.parametrize(
    ("vid_of", "activity", "user", "role", "status", "code"),
    [
        (lambda v: v, "act_missing", ASHA, "user", 404, "activity_not_found"),
        (lambda v: v, "act_01", "u-ravi", "user", 404, "version_not_found"),
        (lambda v: v, "act_01", ASHA, "demo", 403, "demo_read_only"),
    ],
)
def test_refusals(
    versions: FakeVersions, trips: FakeTrips, vid_of: Any, activity: str, user: str,
    role: str, status: int, code: str,
) -> None:  # fmt: skip
    vid = vid_of(add(versions, trips))
    with pytest.raises(AppError) as caught:
        edit(versions, trips, vid, activity, RemoveActivity(action="remove", revision=0),
             role=role, user=user)  # fmt: skip
    assert caught.value.status_code == status
    assert caught.value.code == code


def test_a_stale_revision_is_refused(versions: FakeVersions, trips: FakeTrips) -> None:
    vid = add(versions, trips)
    edit(versions, trips, vid, "act_01", UpdateActivity(action="update", pinned=True, revision=0))
    with pytest.raises(AppError) as caught:
        edit(
            versions,
            trips,
            vid,
            "act_01",
            UpdateActivity(action="update", pinned=False, revision=0),
        )
    assert caught.value.code == "version_changed"


def test_a_meal_stays_in_the_food_line_even_at_a_new_time(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    costs = cost_estimates(JAIPUR, "mid_range", [], fx=None, now=NOW)
    vid = add(versions, trips)
    versions.docs[vid]["days"][0]["slots"][1]["cost"] = costs.meals["lunch"].model_dump(mode="json")
    body = UpdateActivity(action="update", start="19:30", revision=0)  # lunch → evening
    after = edit(versions, trips, vid, "act_02", body)
    assert after.budget is not None
    activities = next(x for x in after.budget.lines if x.category == "activities")
    assert activities.unknown_items == 1  # act_06 only: the meal isn't an unpriced sight


@pytest.fixture
def client(app: FastAPI, versions: FakeVersions, trips: FakeTrips) -> Iterator[TestClient]:
    trips.trip["user_id"] = ALICE
    app.state.settings = SETTINGS
    app.dependency_overrides[get_app_settings] = lambda: SETTINGS
    app.dependency_overrides[get_user_repository] = lambda: FakeUsers()
    app.dependency_overrides[get_trip_repo] = lambda: trips
    app.dependency_overrides[get_version_repo] = lambda: versions
    app.dependency_overrides[get_destination_repo] = lambda: FakeDatasets()
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    yield TestClient(app)


def alices(versions: FakeVersions, trips: FakeTrips) -> str:
    vid = add(versions, trips)
    versions.docs[vid]["user_id"] = ALICE
    return vid


def test_the_route_edits_and_answers_with_the_version(
    client: TestClient, versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = alices(versions, trips)
    url = f"/api/v1/versions/{vid}/activities/act_01"
    response: Response = client.patch(url, json={"action": "remove", "revision": 0},
                                      headers=auth())  # fmt: skip
    assert response.status_code == 200
    assert "act_01" not in [s["id"] for s in response.json()["days"][0]["slots"]]
    bad = client.patch(url, json={"action": "update", "start": "25:00", "revision": 1},
                       headers=auth())  # fmt: skip
    assert bad.status_code == 422


def test_the_demo_cannot_edit_an_activity(
    client: TestClient, versions: FakeVersions, trips: FakeTrips
) -> None:
    """§16.2: an edit is a write. Nothing changes."""
    vid = alices(versions, trips)
    before = copy.deepcopy(versions.docs[vid])
    for body in ({"action": "remove", "revision": 0},
                 {"action": "update", "pinned": True, "revision": 0}):  # fmt: skip
        response = client.patch(f"/api/v1/versions/{vid}/activities/act_01", json=body,
                                headers=auth(role="demo"))  # fmt: skip
        assert response.status_code == 403
        assert error_code(response) == "demo_read_only"
    assert versions.docs[vid] == before


# T-203: reorder within and across days (ITIN-04).


def mins(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def test_moving_a_stop_within_its_day_keeps_the_new_order_and_times_follow(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    after = edit(
        versions, trips, vid, "act_02", MoveActivity(action="move", day=1, index=0, revision=0)
    )
    assert stops(after) == ["act_02", "act_01"]
    first, second = after.days[0].slots
    assert first.start == "13:30" and first.leg_from_previous is None  # first keeps its time
    assert second.leg_from_previous is not None
    visit = first.duration_min.value or 0
    assert mins(second.start) >= mins(first.start) + visit + second.leg_from_previous.min.value  # type: ignore[operator]
    assert mins(second.start) % 5 == 0 and second.slot == "afternoon"


def test_moving_a_stop_to_another_day_relinks_both_days_and_recosts(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    before = read(versions, vid)
    after = edit(
        versions, trips, vid, "act_01", MoveActivity(action="move", day=3, index=2, revision=0)
    )
    assert stops(after, 0) == ["act_02"] and after.days[0].slots[0].leg_from_previous is None
    assert stops(after, 2) == ["act_05", "act_06", "act_01"]
    moved = after.days[2].slots[2]
    assert moved.leg_from_previous is not None and EDITED in str(moved.leg_from_previous.km.source)
    previous = after.days[2].slots[1]
    assert mins(moved.start) >= mins(previous.start)
    assert line(after, "activities") == line(before, "activities")  # same sights, same fees
    assert after.days[1] == before.days[1]  # the day not touched is as it was


def test_later_stops_move_back_only_as_far_as_they_must(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    after = edit(
        versions, trips, vid, "act_01", MoveActivity(action="move", day=3, index=0, revision=0)
    )
    amber, jantar, rawat = after.days[2].slots  # Amber Fort (3 h) now opens day 3 at 09:30
    assert amber.start == "09:30"
    assert jantar.start == "13:30"  # already after Amber Fort ends and the drive: unchanged
    assert rawat.start == "17:30"


def test_a_move_that_runs_past_midnight_is_refused(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = add(versions, trips)
    versions.docs[vid]["days"][2]["slots"][1]["start"] = "23:30"
    with pytest.raises(AppError) as caught:
        edit(
            versions, trips, vid, "act_01", MoveActivity(action="move", day=3, index=2, revision=0)
        )
    assert caught.value.code == "day_too_full"
    with pytest.raises(AppError) as missing:
        edit(
            versions, trips, vid, "act_01", MoveActivity(action="move", day=9, index=0, revision=0)
        )
    assert missing.value.code == "invalid_day"
