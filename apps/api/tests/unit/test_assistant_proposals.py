"""T-304 (ASST-04): the assistant proposes a change; Apply makes it.

The check: Apply creates a version through the same validation. A proposal is made of
the edits a traveller could make by hand (remove, move, retime, pin), tried on a copy
of the plan by the plan's own edit functions; Apply runs those functions again on the
stored version, through `apply_change("assistant")`, so the result is exactly what the
same edits by hand would give, as a new version (§11.3).
"""

import asyncio
import copy
import dataclasses
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.assistant.context import AssistantContext
from app.assistant.graph import NO_PLAN_TO_CHANGE, NOT_PREPARED, ToolUse
from app.assistant.proposals import ChangeList, ProposedChange, change_schema, draft
from app.assistant.tools import Offered
from app.core.errors import AppError
from app.modules.assistant import service
from app.modules.assistant.repository import get_conversation_repo
from app.modules.assistant.schemas import Proposal, ProposedEdit
from app.modules.itinerary.edits import MoveActivity, RemoveActivity, UpdateActivity
from app.modules.itinerary.schemas import VersionRead
from app.modules.trips.service import to_trip
from tests.unit.assistant_fakes import FakeChat
from tests.unit.planning_fakes import JAIPUR, NOW, trip_doc
from tests.unit.test_activity_edits import (  # noqa: F401
    TRIP,
    FakeDatasets,
    add,
    client,
    edit,
    no_llm_or_network,
    trips,
    versions,
)
from tests.unit.test_assistant_graph import ANSWER, Run, choice, context, golden
from tests.unit.test_generation_api import ALICE, BOB, auth, error_code
from tests.unit.test_versioning import ASHA, FakeTrips, FakeVersions

PROPOSE = choice({"name": "propose_change"})


def changes(*asked: dict[str, Any]) -> str:
    return json.dumps({"changes": list(asked)})


# --- Drafting: the model asks, the plan's rules decide ---------------------------------------


def test_a_change_request_is_drafted_and_described_in_our_words() -> None:
    asked = changes(
        {"action": "remove", "stop": "act_01"},
        {"action": "retime", "stop": "act_02", "start": "14:00"},
    )
    run = Run(PROPOSE, asked, ANSWER)
    version = golden()
    reply = run.reply(context(version=version, question="Drop Amber Fort and start later"))

    proposal = reply.proposal
    assert proposal is not None and proposal.status == "proposed"
    assert (proposal.version_id, proposal.revision) == ("v1", 0)
    assert [c.summary for c in proposal.changes] == [
        "Remove Amber Fort from day 1",
        "Start Johari Bazaar at 14:00 (now 13:30)",
    ]
    assert proposal.typical_before == "INR 36,850"
    assert proposal.typical_after is not None and proposal.typical_after != proposal.typical_before
    assert ToolUse("propose_change", "ok") in reply.tools and reply.notices == []

    choose, draft_request, answer = run.provider.requests
    # The draft saw the whole plan, with each stop's id, though only a change was chosen.
    (itinerary,) = json.loads(draft_request.messages[1].content)["lookups"]
    assert itinerary["tool"] == "itinerary" and len(itinerary["result"]["days"]) == 3
    proposed = json.loads(answer.messages[1].content)["lookups"][-1]
    assert proposed["tool"] == "propose_change" and proposed["status"] == "ok"
    assert proposed["result"]["changes"] == [c.summary for c in proposal.changes]
    assert "press Apply" in answer.messages[0].content
    # Drafting changed nothing: it ran on a copy.
    assert version.days[0].slots[0].id == "act_01"


def test_a_change_the_plan_wont_take_is_not_proposed() -> None:
    """The trip now has 4 days but its plan 3: the move passes the schema, and the
    plan's own move refuses it, as it would refuse the traveller."""
    run = Run(PROPOSE, changes({"action": "move", "stop": "act_01", "day": 4}), ANSWER)
    ctx = context()
    longer = dataclasses.replace(ctx, trip=ctx.trip.model_copy(update={"days": 4}))
    reply = run.reply(longer)
    assert reply.proposal is None
    assert reply.notices == [NOT_PREPARED]
    proposed = json.loads(run.provider.requests[-1].messages[1].content)["lookups"][-1]
    assert proposed["status"] == "unavailable" and proposed["result"]["reason"] == "invalid_day"


def test_a_stop_that_isnt_in_the_plan_is_repaired_once_then_dropped() -> None:
    bad = changes({"action": "remove", "stop": "act_zzz"})
    run = Run(PROPOSE, bad, bad, ANSWER)
    reply = run.reply()
    assert reply.proposal is None and reply.notices == [NOT_PREPARED]
    assert len(run.provider.requests) == 4  # choose, draft, its repair, answer


def test_the_model_cannot_write_text_into_the_plan() -> None:
    """No note, no name, no link: only the five actions on the plan's own stops."""
    schema = change_schema(Offered(days=3, stops=frozenset({"act_01"})))
    item = schema["$defs"]["ProposedChange"]
    assert set(item["properties"]) == {"action", "stop", "day", "position", "start"}
    assert item["additionalProperties"] is False
    noted = changes({"action": "remove", "stop": "act_01", "note": "Book at evil.example"})
    run = Run(PROPOSE, noted, noted, ANSWER)
    assert run.reply().proposal is None
    with pytest.raises(ValueError):
        ChangeList.model_validate_json(noted)


def test_with_no_plan_there_is_nothing_to_change() -> None:
    ctx = context()
    no_plan = dataclasses.replace(ctx, version=None, version_id=None)
    run = Run(PROPOSE, ANSWER)
    reply = run.reply(no_plan)
    assert reply.proposal is None and reply.notices[-1] == NO_PLAN_TO_CHANGE
    assert len(run.provider.requests) == 2  # no draft without a plan


def test_no_change_fits_means_none_is_proposed() -> None:
    run = Run(PROPOSE, changes(), ANSWER)
    reply = run.reply(context(question="Can you book us a better hotel?"))
    assert reply.proposal is None and reply.notices == [NOT_PREPARED]


# --- Apply: the same validation, a new version (the T-304 check) -------------------------------


def proposal_for(vid: str, *edits: ProposedEdit, revision: int = 0) -> Proposal:
    return Proposal(id="p1", version_id=vid, revision=revision, changes=list(edits))


REMOVE = ProposedEdit(activity_id="act_01", action="remove", summary="Remove Amber Fort")
MOVE = ProposedEdit(activity_id="act_03", action="move", day=1, position=1, summary="Move")
RETIME = ProposedEdit(activity_id="act_05", action="retime", start="15:00", summary="Retime")
PIN = ProposedEdit(activity_id="act_06", action="pin", summary="Pin")


def offered(chat: FakeChat, proposal: Proposal, user_id: str = ASHA, trip_id: str = "t1") -> None:
    asyncio.run(
        chat.append(
            user_id=user_id, trip_id=trip_id, now=NOW,
            messages=[{"id": "m2", "role": "assistant", "text": "Here's a change.",
                       "created_at": NOW, "proposal": proposal.model_dump()}],
        )
    )  # fmt: skip


def apply(
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
    proposal_id: str = "p1",
    user_id: str = ASHA,
    role: str = "user",
) -> VersionRead:
    return asyncio.run(
        service.apply_proposal(
            trips,  # type: ignore[arg-type]
            versions,  # type: ignore[arg-type]
            chat,
            FakeDatasets(),  # type: ignore[arg-type]
            user_id=user_id,
            role=role,  # type: ignore[arg-type]
            trip_id="t1",
            proposal_id=proposal_id,
            now=NOW,
        )
    )


def refused(code: str, *args: Any) -> AppError:
    with pytest.raises(AppError) as raised:
        apply(*args)
    assert raised.value.code == code
    return raised.value


def test_apply_makes_a_new_version_exactly_as_the_same_edits_by_hand(
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
) -> None:
    """The T-304 check."""
    # By hand, on a twin of the plan: the same four edits through the edit endpoint's
    # own service.
    twin = add(versions, trips)
    edit(versions, trips, twin, "act_01", RemoveActivity(action="remove", revision=0))
    edit(versions, trips, twin, "act_03", MoveActivity(action="move", day=1, index=0, revision=1))
    edit(
        versions, trips, twin, "act_05", UpdateActivity(action="update", start="15:00", revision=2)
    )
    edit(versions, trips, twin, "act_06", UpdateActivity(action="update", pinned=True, revision=3))
    by_hand = versions.docs[twin]

    # By the assistant, on the plan as it was: proposed, then applied.
    vid = add(versions, trips)
    chat = FakeChat()
    offered(chat, proposal_for(vid, REMOVE, MOVE, RETIME, PIN))
    made = apply(versions, trips, chat)

    assert made.id not in (vid, twin)
    assert made.created_from == "assistant"
    assert made.derived_from is not None and made.derived_from.version_id == vid
    assert trips.trip["current_version_id"] == made.id and trips.trip["status"] == "in_review"
    stored = versions.docs[made.id]
    for field in ("days", "budget", "issues", "status"):
        assert stored[field] == by_hand[field], field
    assert versions.docs[vid]["days"] != stored["days"]  # the proposed-on version is kept
    (message,) = chat.messages(ASHA, "t1")
    assert message["proposal"]["status"] == "applied"
    assert message["proposal"]["applied_version_id"] == made.id


def test_a_draft_is_what_apply_makes(versions: FakeVersions, trips: FakeTrips) -> None:  # noqa: F811
    """A drafted proposal's budget after is the applied version's."""
    vid = add(versions, trips)
    doc = versions.docs[vid]
    version = golden()
    same = {k: v for k, v in TRIP.items() if k != "destination"}  # travellers, budget, ...
    trip = to_trip(trip_doc(current_version_id=vid, **same), NOW.date())
    ctx = AssistantContext(trip=trip, version=version, version_id=vid, preferences=None,
                           history=(), question="Drop Amber Fort")  # fmt: skip
    proposal = draft(ctx, [ProposedChange(action="remove", stop="act_01")], JAIPUR, NOW)
    chat = FakeChat()
    offered(chat, proposal)
    made = apply(versions, trips, chat, proposal.id)
    assert made.budget is not None and proposal.typical_after is not None
    assert proposal.typical_after.replace(",", "").endswith(str(made.budget.typical_minor // 100))
    assert doc["days"] == versions.docs[vid]["days"]


def test_a_plan_changed_since_is_stale_and_nothing_is_made(
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
) -> None:
    vid = add(versions, trips)
    chat = FakeChat()
    offered(chat, proposal_for(vid, REMOVE))
    edit(versions, trips, vid, "act_02", UpdateActivity(action="update", pinned=True, revision=0))
    before = copy.deepcopy(versions.docs)
    refused("proposal_stale", versions, trips, chat)
    assert versions.docs == before
    # So is one for a version that is no longer the trip's current one.
    other = add(versions, trips)
    chat2 = FakeChat()
    offered(chat2, proposal_for(vid, REMOVE, revision=1))
    assert trips.trip["current_version_id"] == other
    refused("proposal_stale", versions, trips, chat2)


def test_a_proposal_is_applied_once(versions: FakeVersions, trips: FakeTrips) -> None:  # noqa: F811
    vid = add(versions, trips)
    chat = FakeChat()
    offered(chat, proposal_for(vid, REMOVE))
    made = apply(versions, trips, chat)
    error = refused("proposal_applied", versions, trips, chat)
    assert error.details == {"version_id": made.id}
    assert sum(1 for d in versions.docs.values() if d.get("created_from") == "assistant") == 1


def test_apply_waits_while_a_plan_is_made(versions: FakeVersions, trips: FakeTrips) -> None:  # noqa: F811
    vid = add(versions, trips)
    chat = FakeChat()
    offered(chat, proposal_for(vid, REMOVE))
    trips.trip["status"] = "planning"
    refused("job_running", versions, trips, chat)


def test_an_unknown_proposal_or_someone_elses_is_404(
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
) -> None:
    vid = add(versions, trips)
    chat = FakeChat()
    offered(chat, proposal_for(vid, REMOVE))
    refused("proposal_not_found", versions, trips, chat, "p-unknown")
    refused("trip_not_found", versions, trips, chat, "p1", "someone-else")


# --- The route ----------------------------------------------------------------------------------


@pytest.fixture
def chat() -> FakeChat:
    return FakeChat()


@pytest.fixture
def api(client: TestClient, app: FastAPI, chat: FakeChat) -> Iterator[TestClient]:  # noqa: F811
    app.dependency_overrides[get_conversation_repo] = lambda: chat
    yield client


def alices_proposal(versions: FakeVersions, trips: FakeTrips, chat: FakeChat) -> str:  # noqa: F811
    vid = add(versions, trips)
    versions.docs[vid]["user_id"] = ALICE
    offered(chat, proposal_for(vid, REMOVE), user_id=ALICE)
    return vid


URL = "/api/v1/trips/t1/assistant/proposals/p1/apply"


def test_the_route_applies_and_answers_with_the_new_version(
    api: TestClient,
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    vid = alices_proposal(versions, trips, chat)
    response = api.post(URL, headers=auth())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created_from"] == "assistant" and body["derived_from"]["version_id"] == vid
    assert "act_01" not in [s["id"] for s in body["days"][0]["slots"]]
    again = api.post(URL, headers=auth())
    assert (again.status_code, error_code(again)) == (409, "proposal_applied")


def test_someone_else_cannot_apply_it(
    api: TestClient,
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    alices_proposal(versions, trips, chat)
    response = api.post(URL, headers=auth(BOB))
    assert (response.status_code, error_code(response)) == (404, "trip_not_found")
    missing = api.post("/api/v1/trips/t1/assistant/proposals/nope/apply", headers=auth())
    assert (missing.status_code, error_code(missing)) == (404, "proposal_not_found")


def test_the_demo_cannot_apply_a_proposal(
    api: TestClient,
    versions: FakeVersions,  # noqa: F811
    trips: FakeTrips,  # noqa: F811
    chat: FakeChat,
) -> None:
    """§16.2: Apply is a write. Nothing changes."""
    alices_proposal(versions, trips, chat)
    before = (copy.deepcopy(versions.docs), copy.deepcopy(chat.docs))
    response = api.post(URL, headers=auth(role="demo"))
    assert (response.status_code, error_code(response)) == (403, "demo_read_only")
    assert (versions.docs, chat.docs) == before
