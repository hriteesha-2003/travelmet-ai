"""The demo account's trips: real generations, recorded once (DISC-04, T-131).

The demo must open a finished trip without calling an LLM (AC-13), and it must not
show anything the pipeline didn't produce (NFR-010). So its trips are recorded from
real runs: `scripts/record_demo.py` plans each trip on a running stack (places,
routes, weather, prices and the Planner, as any user's), approves it, and saves
what the API returned to `data/demo/<slug>.json` at the repo root. `scripts/seed_demo.py` loads
those files into the demo account. Nothing here invents or edits a value: a
recording is stored as the API gave it, with new ids.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from app.modules.itinerary.schemas import ItineraryVersion, VersionRead
from app.modules.trips.schemas import Trip


def _repo_data_dir() -> Path:
    """data/demo at the repo root, beside data/destinations. Only the scripts read it;
    like dataset.py, the lookup doesn't assume the repo layout inside the API image."""
    here = Path(__file__).resolve()
    root = here.parents[5] if len(here.parents) > 5 else here.parents[-1]
    return root / "data" / "demo"


RECORDINGS = _repo_data_dir()
WANTED = 3  # DISC-04: three pre-generated trips


class RecordingError(Exception):
    """One or more recordings are invalid; the message names each file and problem."""


class Recording(BaseModel):
    """One recorded trip: the trip and its approved version, as the API returned them."""

    model_config = ConfigDict(extra="forbid")

    recorded_at: datetime
    trip: Trip
    version: VersionRead

    @model_validator(mode="after")
    def _complete(self) -> "Recording":
        trip, version = self.trip, self.version
        if version.generation is None:
            raise ValueError("the version must come from a generation, not an edit")
        if version.status != "approved" or trip.status != "approved":
            raise ValueError("a demo trip and its version must be approved")
        if version.trip_id != trip.id or trip.approved_version_id != version.id:
            raise ValueError("the version must be this trip's approved version")
        return self


def load(directory: Path = RECORDINGS) -> list[Recording]:
    """Every `*.json` recording, by file name; all are validated before any is used."""
    found: list[Recording] = []
    problems: list[str] = []
    for path in sorted(directory.glob("*.json")):
        try:
            found.append(Recording.model_validate(json.loads(path.read_text(encoding="utf-8"))))
        except (ValidationError, ValueError) as exc:
            problems.append(f"{path.name}: {exc}")
    seen: dict[str, str] = {}
    for recording in found:
        name = recording.trip.destination.name
        job = recording.version.generation.job_id if recording.version.generation else ""
        if job in seen:
            problems.append(f"{name}: the same generation as {seen[job]}")
        seen[job] = name
    if problems:
        raise RecordingError("\n".join(problems))
    return found


def recorded(job_id: str) -> str:
    """A recorded job's id, as the demo's copy names it.

    The jobs ran in the recorder's account. The copy still names them, but marked, so
    it never claims another version's job: versions allow one per generation job
    (T-125), and the recorder's own copy may be in the same database.
    """
    return job_id if job_id.startswith("recorded:") else f"recorded:{job_id}"


def documents(recording: Recording, *, user_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The trip and version documents for the demo account, with new ids.

    The same shapes the API writes (trips.service.create, save_version), so the app
    reads them like any other trip. New ids, and job ids marked as recorded: the
    recording's came from another account, and may still be in use in this database.
    Every other field is stored as recorded.
    """
    trip_id, version_id = ObjectId(), ObjectId()
    trip = recording.trip
    trip_doc: dict[str, Any] = {
        **trip.model_dump(mode="json", exclude={"id", "group", "active_job_id"}),
        "_id": trip_id,
        "user_id": user_id,
        "current_version_id": str(version_id),
        "approved_version_id": str(version_id),
        "created_at": trip.created_at,
        "updated_at": trip.updated_at,
    }
    fields = recording.version.model_dump(by_alias=True, exclude={"id"})
    for part in ("generation", "review"):
        if fields[part] is not None:
            fields[part]["job_id"] = recorded(fields[part]["job_id"])
    version = ItineraryVersion.model_validate(
        {**fields, "trip_id": str(trip_id), "user_id": user_id}
    )
    version_doc: dict[str, Any] = {
        **version.model_dump(mode="json", by_alias=True),
        "_id": version_id,
        "created_at": version.created_at,
        "updated_at": version.updated_at,
    }
    return trip_doc, version_doc
