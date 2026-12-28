"""T-201 check: the versioning rules of §11.3, each covered (ITIN-06).

In-memory fakes keep the repositories' rules: a version number is taken once per trip,
an edit in place needs the version still under review and at the same revision. The
versions are the golden Jaipur fixtures.
"""

import asyncio
import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId

from app.core.db import Document
from app.core.errors import AppError
from app.modules.auth.tokens import Role
from app.modules.itinerary.changes import Change, apply_change, makes_new_version
from app.modules.itinerary.repository import REVIEWABLE, SavedVersion
from app.modules.itinerary.schemas import VersionRead

FIXTURES = Path(__file__).parents[4] / "packages" / "contracts" / "fixtures" / "itinerary"
NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
ASHA, RAVI, TRIP = "u-asha", "u-ravi", "t1"
CRITICAL = {"check": "opening_hours", "severity": "critical", "day": 1, "message": "Closed."}


class FakeVersions:
    def __init__(self) -> None:
        self.docs: dict[str, Document] = {}

    def add(self, *, status: str = "proposed", version: int = 1) -> str:
        name = "jaipur_needs_review.json" if status == "needs_review" else "jaipur_proposed.json"
        doc: Document = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        vid = str(ObjectId())
        doc |= {"_id": ObjectId(vid), "user_id": ASHA, "trip_id": TRIP, "version": version}
        doc["status"] = status
        if status in ("approved", "rejected"):
            decision = "approve" if status == "approved" else "reject"
            doc["review"] = {"decision": decision, "acknowledged_issues": False, "note": None,
                             "decided_at": NOW.isoformat(), "job_id": "j-review"}  # fmt: skip
        self.docs[vid] = doc
        return vid

    async def get(self, *, user_id: str, version_id: str) -> Document | None:
        doc = self.docs.get(version_id)
        return copy.deepcopy(doc) if doc and doc["user_id"] == user_id else None

    async def save_derived(self, *, user_id: str, trip_id: str, build: Any) -> SavedVersion:
        number = max(d["version"] for d in self.docs.values() if d["trip_id"] == trip_id) + 1
        doc = build(number)
        assert "generation" not in doc
        vid = str(ObjectId())
        self.docs[vid] = {**doc, "_id": ObjectId(vid)}
        return SavedVersion(vid, number, doc["status"], True)

    async def edit_in_place(
        self, *, user_id: str, version_id: str, revision: int, changes: Document, now: datetime
    ) -> Document | None:
        doc = self.docs.get(version_id)
        if not doc or doc["user_id"] != user_id or doc["status"] not in REVIEWABLE:
            return None
        if doc.get("revision", 0) != revision:
            return None
        doc.update({**changes, "revision": revision + 1, "updated_at": now})
        return copy.deepcopy(doc)


class FakeTrips:
    def __init__(self) -> None:
        self.trip: Document = {"_id": TRIP, "user_id": ASHA, "status": "in_review",
                               "current_version_id": None, "approved_version_id": None}  # fmt: skip

    async def get(self, *, user_id: str, trip_id: str) -> Document | None:
        return dict(self.trip) if user_id == self.trip["user_id"] and trip_id == TRIP else None

    async def set_current_version(
        self, *, user_id: str, trip_id: str, version_id: str, now: datetime
    ) -> bool:
        self.trip["current_version_id"] = version_id
        return True

    async def set_status(self, *, user_id: str, trip_id: str, status: str, now: datetime) -> bool:
        self.trip["status"] = status
        return True


@pytest.fixture
def versions() -> FakeVersions:
    return FakeVersions()


@pytest.fixture
def trips() -> FakeTrips:
    return FakeTrips()


def renamed_day_one(title: str) -> Any:
    """An edit: day 1's title changed, the rest as it was."""

    def content(source: Document) -> Document:
        days = copy.deepcopy(source["days"])
        days[0]["title"]["value"] = title
        return {"days": days}

    return content


def change(
    versions: FakeVersions,
    trips: FakeTrips,
    vid: str,
    kind: Change,
    content: Any = None,
    *,
    user: str = ASHA,
    role: Role = "user",
    revision: int | None = None,
) -> VersionRead:
    return asyncio.run(
        apply_change(
            versions,  # type: ignore[arg-type]
            trips,  # type: ignore[arg-type]
            user_id=user,
            role=role,
            version_id=vid,
            change=kind,
            content=content or (lambda source: {}),
            now=NOW,
            revision=revision,
        )
    )


def refused(
    versions: FakeVersions, trips: FakeTrips, vid: str, kind: Change, **kw: Any
) -> AppError:
    with pytest.raises(AppError) as caught:
        change(versions, trips, vid, kind, renamed_day_one("Changed"), **kw)
    return caught.value


def title(read: VersionRead) -> str:
    return str(read.days[0].title.value)


@pytest.mark.parametrize(
    ("kind", "status", "new"),
    [
        ("edit", "proposed", False),
        ("edit", "needs_review", False),
        ("edit", "approved", True),
        ("edit", "rejected", True),
        ("restore", "proposed", True),
        ("restore", "approved", True),
        ("assistant", "proposed", True),
        ("assistant", "approved", True),
    ],
)
def test_the_rules(kind: Change, status: str, new: bool) -> None:
    assert makes_new_version(kind, status) is new


def test_editing_a_proposed_version_changes_it_in_place(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = versions.add()
    trips.trip["current_version_id"] = vid

    first = change(versions, trips, vid, "edit", renamed_day_one("Forts first"))
    second = change(versions, trips, vid, "edit", renamed_day_one("Forts, then bazaars"))

    assert len(versions.docs) == 1  # no version per drag
    assert (second.id, second.version, second.revision) == (vid, 1, 2)
    assert (first.revision, title(second)) == (1, "Forts, then bazaars")
    assert second.created_from == "generation"  # still the generated version
    assert trips.trip["current_version_id"] == vid


def test_an_edit_in_place_rechecks_the_status(versions: FakeVersions, trips: FakeTrips) -> None:
    vid = versions.add(status="needs_review")
    trips.trip["current_version_id"] = vid

    fixed = change(versions, trips, vid, "edit", lambda s: {"issues": []})
    assert fixed.status == "proposed"
    broken = change(versions, trips, vid, "edit", lambda s: {"issues": [CRITICAL]})
    assert broken.status == "needs_review"


def test_the_first_edit_of_an_approved_version_makes_a_new_one(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    approved = versions.add(status="approved")
    trips.trip |= {
        "current_version_id": approved,
        "approved_version_id": approved,
        "status": "approved",
    }

    edited = change(versions, trips, approved, "edit", renamed_day_one("A slower day one"))

    assert edited.id != approved and edited.version == 2
    assert (edited.status, edited.created_from, edited.review) == ("proposed", "edit", None)
    assert edited.derived_from is not None and edited.derived_from.version_id == approved
    assert edited.generation is None and edited.revision == 0
    assert title(edited) == "A slower day one"
    kept = versions.docs[approved]  # the approved plan is untouched, and still approved
    assert kept["status"] == "approved" and kept["days"][0]["title"]["value"] != "A slower day one"
    assert trips.trip == {**trips.trip, "current_version_id": edited.id,
                          "approved_version_id": approved, "status": "in_review"}  # fmt: skip

    again = change(versions, trips, edited.id, "edit", renamed_day_one("Slower still"))
    assert (again.id, again.version, len(versions.docs)) == (edited.id, 2, 2)  # now in place


def test_a_restore_is_a_new_version_with_exactly_the_old_plan(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    old = versions.add(status="approved")
    newer = versions.add(version=2)
    trips.trip["current_version_id"] = newer
    change(versions, trips, newer, "edit", renamed_day_one("Changed since"))

    restored = change(versions, trips, old, "restore")

    assert restored.version == 3 and restored.created_from == "restore"
    original = {k: v for k, v in versions.docs[old].items() if k != "_id"}
    assert restored.days == VersionRead.model_validate({**original, "id": old}).days
    assert restored.budget == VersionRead.model_validate({**original, "id": old}).budget
    assert restored.status == "proposed" and restored.review is None  # to be approved again
    assert trips.trip["current_version_id"] == restored.id
    assert versions.docs[old]["status"] == "approved"


def test_an_assistant_change_is_always_a_new_version(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = versions.add()
    trips.trip["current_version_id"] = vid

    applied = change(versions, trips, vid, "assistant", renamed_day_one("As suggested"))

    assert applied.version == 2 and applied.created_from == "assistant"
    assert versions.docs[vid]["days"][0]["title"]["value"] != "As suggested"


def test_only_the_current_version_can_be_edited(versions: FakeVersions, trips: FakeTrips) -> None:
    old = versions.add()
    trips.trip["current_version_id"] = versions.add(version=2)

    kinds: tuple[Change, ...] = ("edit", "assistant")
    for kind in kinds:
        assert refused(versions, trips, old, kind).code == "version_not_current"
    assert (
        refused(versions, trips, trips.trip["current_version_id"], "restore").code
        == "version_is_current"
    )


def test_an_edit_made_on_an_old_revision_is_refused(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = versions.add()
    trips.trip["current_version_id"] = vid
    change(versions, trips, vid, "edit", renamed_day_one("From the other tab"), revision=0)

    error = refused(versions, trips, vid, "edit", revision=0)

    assert (error.status_code, error.code) == (409, "version_changed")
    assert versions.docs[vid]["days"][0]["title"]["value"] == "From the other tab"


def test_nothing_changes_while_a_plan_is_being_made(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = versions.add()
    trips.trip |= {"current_version_id": vid, "status": "planning"}
    assert refused(versions, trips, vid, "edit").code == "job_running"


def test_another_users_version_is_not_found_and_the_demo_cannot_change_any(
    versions: FakeVersions, trips: FakeTrips
) -> None:
    vid = versions.add()
    trips.trip["current_version_id"] = vid

    assert refused(versions, trips, vid, "edit", user=RAVI).status_code == 404
    assert refused(versions, trips, vid, "edit", role="demo").code == "demo_read_only"
    assert versions.docs[vid].get("revision", 0) == 0
