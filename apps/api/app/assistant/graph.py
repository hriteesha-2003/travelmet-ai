"""The assistant's graph (§10.9, ASST-01–ASST-03, T-302): one LLM node, read-only tools.

    START → assistant → tools → assistant → END

The `assistant` node is the only one that calls the model, twice per question:

1. With no lookups yet, it asks which would help (JSON, at most 3, `ToolChoice`). An
   answer that breaks the schema even after its one repair (§17) means no lookups:
   the question is still answered, from the trip alone.
2. After `tools` has run them, it writes the answer, streamed piece by piece to
   `AssistantDeps.on_delta` (ASST-02). If the traveller asked for a change
   (`propose_change`, T-304), it first drafts it (JSON, `ChangeList`), checked in code
   by the plan's own edit rules (app/assistant/proposals.py); the answer describes it
   and the reply carries it, for the traveller to Apply or not (ASST-04).

`tools` runs the chosen lookups at the same time (app/assistant/tools.py). Nothing in
the graph writes: the worker stores the answer (T-303), and a change the traveller
wants goes through Apply (T-304). A lookup that came back unavailable adds its own
sentence to the reply's `notices`, so the traveller is told even if the model isn't
(§14). There is no checkpointer: a question is short, and asked again if lost.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from app.assistant.context import AssistantContext
from app.assistant.prompt import answer_messages, choose_messages, propose_messages
from app.assistant.proposals import ChangeList, change_schema, draft
from app.assistant.tools import (
    LABEL,
    Status,
    ToolCall,
    ToolChoice,
    ToolName,
    ToolResult,
    Tools,
    choice_schema,
    offered_by,
)
from app.core.errors import AppError
from app.llm.base import GenerateOptions, LlmError, OnDelta
from app.llm.calls import CallContext, LlmClient
from app.llm.structured import generate_validated
from app.modules.assistant.schemas import Proposal

logger = logging.getLogger(__name__)

NODE = "assistant"
TOOLS_NODE = "tools"
CHOOSE_OPTIONS = GenerateOptions(temperature=0.0, max_output_tokens=300, schema_name="lookups")
PROPOSE_OPTIONS = GenerateOptions(temperature=0.0, max_output_tokens=500, schema_name="changes")
ANSWER_OPTIONS = GenerateOptions(temperature=0.3, max_output_tokens=450)
NO_PLAN_TO_CHANGE = "There's no plan for this trip yet, so there's nothing to change."
NOT_PREPARED = "The change you asked for couldn't be made to this plan, so nothing is proposed."

Progress = Callable[[str, str], Awaitable[None]]  # (node, plain-language message)


async def _ignore_delta(_: str) -> None:
    return None


async def _ignore_progress(_node: str, _message: str) -> None:
    return None


@dataclass(frozen=True)
class AssistantDeps:
    llm: LlmClient
    tools: Tools
    job_id: str | None = None  # recorded with each model call (PLAT-04)
    on_delta: OnDelta = field(default=_ignore_delta)
    progress: Progress = field(default=_ignore_progress)


class AssistantState(TypedDict, total=False):
    context: AssistantContext
    calls: list[ToolCall]
    propose: bool  # the traveller asked for a change (T-304)
    results: list[ToolResult]
    proposal: Proposal | None
    reply: str


@dataclass(frozen=True)
class ToolUse:
    name: ToolName
    status: Status
    reason: str | None = None


@dataclass(frozen=True)
class Reply:
    text: str  # the model's answer (llm_generated)
    tools: list[ToolUse]
    notices: list[str]  # one per unavailable lookup, in our words
    proposal: Proposal | None = None  # a change for the traveller to Apply, or not (T-304)


Graph = CompiledStateGraph[AssistantState, AssistantDeps, AssistantState, AssistantState]


def build_graph() -> StateGraph[AssistantState, AssistantDeps, AssistantState, AssistantState]:
    graph = StateGraph(AssistantState, context_schema=AssistantDeps)
    graph.add_node(NODE, assistant)
    graph.add_node(TOOLS_NODE, tools)
    graph.add_edge(START, NODE)
    graph.add_conditional_edges(NODE, after_assistant, [TOOLS_NODE, END])
    graph.add_edge(TOOLS_NODE, NODE)
    return graph


def after_assistant(state: AssistantState) -> str:
    return END if "reply" in state else TOOLS_NODE


async def assistant(state: AssistantState, runtime: Runtime[AssistantDeps]) -> AssistantState:
    deps, context = runtime.context, state["context"]
    if "results" not in state:
        return {"calls": await choose(deps, context)}
    lookups = [r.lookup() for r in state["results"]]
    proposal: Proposal | None = None
    if state.get("propose"):
        await deps.progress(NODE, "Preparing the change")
        proposal, lookup = await propose(deps, context, lookups)
        lookups.append(lookup)
    await deps.progress(NODE, "Writing the answer")
    response = await deps.llm.stream_text(
        answer_messages(context, lookups),
        ANSWER_OPTIONS,
        context=CallContext(node=NODE, job_id=deps.job_id, kind="stream"),
        on_delta=deps.on_delta,
    )
    text = response.content.strip()
    if not text:
        raise LlmError("llm_bad_response", "The model wrote no answer.", deps.llm.provider.name)
    return {"reply": text, "proposal": proposal}


async def tools(state: AssistantState, runtime: Runtime[AssistantDeps]) -> AssistantState:
    deps, context = runtime.context, state["context"]
    chosen = state.get("calls", [])
    propose = any(c.name == "propose_change" for c in chosen)
    calls = [c for c in chosen if c.name != "propose_change"]
    if propose and not any(c.name == "itinerary" and c.day is None for c in calls):
        # A change is drafted from the whole plan: its stops, ids and times.
        calls = [c for c in calls if c.name != "itinerary"] + [ToolCall(name="itinerary")]
    for call in calls:
        await deps.progress(TOOLS_NODE, f"Looking at {LABEL[call.name].lower()}")
    return {"results": await deps.tools.run_all(calls, context), "propose": propose}


async def propose(
    deps: AssistantDeps, context: AssistantContext, lookups: list[dict[str, Any]]
) -> tuple[Proposal | None, dict[str, Any]]:
    """The change the traveller asked for, drafted by the model and checked in code
    (app/assistant/proposals.py), and the lookup that tells the answer about it."""

    def unavailable(reason: str, sentence: str) -> tuple[None, dict[str, Any]]:
        return None, {"tool": "propose_change", "args": {}, "status": "unavailable",
                      "result": {"unavailable": sentence, "reason": reason}}  # fmt: skip

    if context.version is None:
        return unavailable("no_plan_yet", NO_PLAN_TO_CHANGE)
    offered = offered_by(context)
    try:
        asked = await generate_validated(
            deps.llm,
            propose_messages(context, lookups),
            ChangeList,
            context=CallContext(node=NODE, job_id=deps.job_id),
            options=PROPOSE_OPTIONS,
            output_schema=change_schema(offered),
            validation_context=offered,
        )
    except LlmError as error:
        if error.code != "llm_invalid_output":
            raise
        return unavailable("invalid_change", NOT_PREPARED)
    if not asked.value.changes:
        return unavailable("no_change_fits", NOT_PREPARED)
    try:
        dataset = await deps.tools.dataset_for(context)
        proposal = draft(context, asked.value.changes, dataset, deps.tools.clock())
    except AppError as refused:  # the plan's own edit rules said no
        logger.info("assistant_change_refused", extra={"job_id": deps.job_id, "code": refused.code})
        return unavailable(refused.code, NOT_PREPARED)
    result = {
        "changes": [c.summary for c in proposal.changes],
        "typical_total_before": proposal.typical_before,
        "typical_total_after": proposal.typical_after,
        "applied": False,
    }
    return proposal, {"tool": "propose_change", "args": {}, "status": "ok", "result": result}


async def choose(deps: AssistantDeps, context: AssistantContext) -> list[ToolCall]:
    offered = offered_by(context)
    try:
        chosen = await generate_validated(
            deps.llm,
            choose_messages(context),
            ToolChoice,
            context=CallContext(node=NODE, job_id=deps.job_id),
            options=CHOOSE_OPTIONS,
            output_schema=choice_schema(offered),
            validation_context=offered,
        )
    except LlmError as error:
        if error.code != "llm_invalid_output":
            raise  # no model: the question can't be answered at all
        logger.info("assistant_lookups_skipped", extra={"job_id": deps.job_id})
        return []
    unique: list[ToolCall] = []
    for call in chosen.value.tools:
        if call not in unique:
            unique.append(call)
    return unique


class AssistantGraph:
    """Answers one question. Built once per worker; `reply` runs the graph."""

    def __init__(self) -> None:
        self._graph: Graph = build_graph().compile()

    async def reply(self, deps: AssistantDeps, context: AssistantContext) -> Reply:
        # §16.8: no prompt or trip text may go to LangSmith, whatever the environment says.
        with tracing_context(enabled=False):
            state = await self._graph.ainvoke({"context": context}, context=deps)
        results: list[ToolResult] = state.get("results", [])
        notices: list[str] = []
        for result in results:
            if result.status == "unavailable" and result.notice and result.notice not in notices:
                notices.append(result.notice)
        proposal = state.get("proposal")
        uses = [ToolUse(r.call.name, r.status, r.reason) for r in results]
        if state.get("propose"):
            uses.append(ToolUse("propose_change", "ok" if proposal else "unavailable"))
            if proposal is None:
                no_plan = context.version is None
                notices.append(NO_PLAN_TO_CHANGE if no_plan else NOT_PREPARED)
        return Reply(text=state["reply"], tools=uses, notices=notices, proposal=proposal)
