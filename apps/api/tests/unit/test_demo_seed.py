"""Seeding the demo account from recorded trips (DISC-04, AC-13, T-131).

The recordings must be real, approved generations, and the seed must store them as
the API gave them: only the ids and the owner change. The recording used here is
test data built from the contract fixture; nothing in it is seeded anywhere.
The repository against a real MongoDB is in tests/integration/test_demo_mongodb.py.
"""

import asyncio
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId

from app.modules.auth.passwords import verify_password
from app.modules.demo import recordings, service
from app.modules.demo.recordings import Recording, RecordingError, documents, load, recorded
from app.modules.demo.repository import NotTheDemoError
from app.modules.itinerary.schemas import ItineraryVersion
from app.modules.trips.service import to_trip
from tests.unit.planning_fakes import trip_doc

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import seed_demo  # noqa: E402

FIXTURE = Path(__file__).parents[4] / "packages/contracts/fixtures/itinerary/jaipur_proposed.json"
NOW = datetime(2027, 1, 20, 9, 0, tzinfo=UTC)
RECORDER = "6b2a532ef86b6a132e45bded"
DEMO = "6c0000000000000000000001"


def recording(**over: Any) -> dict[str, Any]:
    """A recording as record_demo.py writes it: an approved trip and its version."""
    trip_id, version_id = ObjectId(), ObjectId()
    version = json.loads(FIXTURE.read_text(encoding="utf-8"))
    version["generation"]["job_id"] = f"job_{ObjectId()}"  # each trip has its own run
    version |= {
        "id": str(version_id),
        "trip_id": str(trip_id),
        "user_id": RECORDER,
        "status": "approved",
        "review": {
            "decision": "approve",
            "acknowledged_issues": False,
            "decided_at": "2027-01-03T10:05:00Z",
            "job_id": "job_review",
        },
    }
    doc = trip_doc(
        _id=trip_id,
        user_id=RECORDER,
        status="approved",
        current_version_id=str(version_id),
        approved_version_id=str(version_id),
    )
    trip = to_trip(doc, date(2027, 1, 3)).model_dump(mode="json")
    return {"recorded_at": "2027-01-03T10:06:00Z", "trip": trip, "version": version} | over


def write(directory: Path, name: str, data: dict[str, Any]) -> None:
    (directory / name).write_text(json.dumps(data), encoding="utf-8")


# --- what counts as a recording -------------------------------------------------------


def test_a_recorded_trip_is_valid() -> None:
    Recording.model_validate(recording())


def test_an_edited_version_is_not_a_recording() -> None:
    data = recording()
    data["version"] |= {"generation": None, "created_from": "edit"}
    with pytest.raises(ValueError, match="generation"):
        Recording.model_validate(data)


def test_an_unapproved_trip_is_not_a_recording() -> None:
    data = recording()
    data["version"] |= {"status": "proposed", "review": None}
    with pytest.raises(ValueError, match="approved"):
        Recording.model_validate(data)


def test_the_version_must_belong_to_the_trip() -> None:
    data = recording()
    data["version"]["trip_id"] = str(ObjectId())
    with pytest.raises(ValueError, match="this trip's approved version"):
        Recording.model_validate(data)


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(ValueError, match="extra"):
        Recording.model_validate(recording(note="hand-written"))


def test_one_bad_file_stops_the_whole_load(tmp_path: Path) -> None:
    write(tmp_path, "jaipur.json", recording())
    broken = recording()
    broken["version"]["days"][0]["slots"][0]["place"]["name"] = {"value": "No source"}
    write(tmp_path, "kolkata.json", broken)
    with pytest.raises(RecordingError, match=r"kolkata\.json"):
        load(tmp_path)


def test_the_same_generation_twice_is_refused(tmp_path: Path) -> None:
    twin = recording()
    write(tmp_path, "jaipur.json", twin)
    write(tmp_path, "jaipur-copy.json", twin)
    with pytest.raises(RecordingError, match="the same generation"):
        load(tmp_path)


def test_recordings_load_in_file_order(tmp_path: Path) -> None:
    for name in ("singapore.json", "jaipur.json"):
        write(tmp_path, name, recording())
    assert len(load(tmp_path)) == 2
    assert load(tmp_path / "missing") == []


def test_every_committed_recording_is_valid() -> None:
    """The files in data/demo: what seed_demo.py --check checks in CI."""
    load(recordings.RECORDINGS)


# --- the documents the seed stores ----------------------------------------------------


def test_a_seeded_trip_is_the_recording_with_new_ids_and_the_demo_owner() -> None:
    rec = Recording.model_validate(recording())
    trip, version = documents(rec, user_id=DEMO)

    assert trip["user_id"] == version["user_id"] == DEMO
    assert trip["_id"] != ObjectId(rec.trip.id) and version["_id"] != ObjectId(rec.version.id)
    assert version["trip_id"] == str(trip["_id"])
    assert trip["current_version_id"] == trip["approved_version_id"] == str(version["_id"])
    assert "id" not in trip and "group" not in trip and "active_job_id" not in trip

    # Everything the pipeline produced is stored exactly as recorded; the jobs that
    # made and approved it are named, marked as recorded ones.
    as_recorded = rec.version.model_dump(mode="json", by_alias=True)
    for field in ("days", "budget", "issues", "fx", "version", "status", "created_from"):
        assert version[field] == as_recorded[field], field
    for part in ("generation", "review"):
        job = as_recorded[part]["job_id"]
        assert version[part] == as_recorded[part] | {"job_id": f"recorded:{job}"}, part
    assert trip["destination"] == rec.trip.destination.model_dump(mode="json")
    assert trip["budget"] == rec.trip.budget.model_dump(mode="json")
    ItineraryVersion.model_validate({k: v for k, v in version.items() if k != "_id"})


def test_a_recorded_job_is_marked_once() -> None:
    assert recorded("job_1") == "recorded:job_1"
    assert recorded(recorded("job_1")) == "recorded:job_1"


def test_seeded_trips_read_back_like_any_trip() -> None:
    rec = Recording.model_validate(recording())
    trip, _ = documents(rec, user_id=DEMO)
    read = to_trip(trip, date(2027, 1, 3))
    assert read.status == "approved"
    assert read.model_dump(exclude={"id", "current_version_id", "approved_version_id"}) == (
        rec.trip.model_dump(exclude={"id", "current_version_id", "approved_version_id"})
    )


# --- the seed -------------------------------------------------------------------------


class FakeDemoRepo:
    def __init__(self, holder_role: str | None = None) -> None:
        self.user: dict[str, Any] | None = (
            None if holder_role is None else {"id": "u_other", "role": holder_role}
        )
        self.trips: list[dict[str, Any]] = []
        self.versions: list[dict[str, Any]] = []
        self.hashes: list[str] = []

    async def ensure_user(self, *, password_hash: str, now: datetime) -> str:
        self.hashes.append(password_hash)
        if self.user is None:
            self.user = {"id": DEMO, "role": "demo", "password_hash": password_hash}
        if self.user["role"] != "demo":
            raise NotTheDemoError("demo@travelmet.invalid")
        return str(self.user["id"])

    async def replace_trips(
        self, *, user_id: str, trips: list[dict[str, Any]], versions: list[dict[str, Any]]
    ) -> None:
        self.trips = [t for t in self.trips if t["user_id"] != user_id] + trips
        self.versions = [v for v in self.versions if v["user_id"] != user_id] + versions

    async def count_trips(self, *, user_id: str) -> int:
        return sum(t["user_id"] == user_id for t in self.trips)


def test_the_seed_makes_the_account_and_loads_the_trips() -> None:
    repo = FakeDemoRepo()
    recs = [Recording.model_validate(recording()) for _ in range(3)]
    seeded = asyncio.run(service.seed(repo, recs, now=NOW))  # type: ignore[arg-type]
    assert seeded == service.Seeded(user_id=DEMO, trips=3)
    assert {v["trip_id"] for v in repo.versions} == {str(t["_id"]) for t in repo.trips}


def test_seeding_twice_leaves_the_same_three_trips() -> None:
    repo = FakeDemoRepo()
    recs = [Recording.model_validate(recording()) for _ in range(3)]
    asyncio.run(service.seed(repo, recs, now=NOW))  # type: ignore[arg-type]
    seeded = asyncio.run(service.seed(repo, recs, now=NOW))  # type: ignore[arg-type]
    assert seeded.trips == 3 and len(repo.versions) == 3


def test_the_demo_password_is_random_and_not_kept() -> None:
    repo = FakeDemoRepo()
    asyncio.run(service.seed(repo, [], now=NOW))  # type: ignore[arg-type]
    asyncio.run(service.seed(repo, [], now=NOW))  # type: ignore[arg-type]
    first, second = repo.hashes
    assert first != second
    assert not verify_password(first, "") and not verify_password(first, "demo")


def test_the_seed_refuses_an_ordinary_account_at_the_demo_address() -> None:
    repo = FakeDemoRepo(holder_role="user")
    with pytest.raises(NotTheDemoError):
        asyncio.run(service.seed(repo, [], now=NOW))  # type: ignore[arg-type]
    assert repo.trips == []


# --- scripts/seed_demo.py --check -----------------------------------------------------


def test_check_reports_the_recordings_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "jaipur.json", recording())
    monkeypatch.setattr(seed_demo, "load", lambda: load(tmp_path))
    monkeypatch.setattr(seed_demo, "seed", lambda _: pytest.fail("--check must not write"))
    assert seed_demo.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "1 of 3 demo trips recorded: Jaipur" in out
    assert "record_demo.py" in out


def test_check_fails_on_an_invalid_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "jaipur.json", recording(note="hand-written"))
    monkeypatch.setattr(seed_demo, "load", lambda: load(tmp_path))
    assert seed_demo.main(["--check"]) == 1
    assert "INVALID" in capsys.readouterr().out
