# ADR 0057: The assistant's graph and read-only tools

- Status: accepted
- Date: 2026-12-25
- Related: blueprint ASST-01, ASST-02, ASST-03, §10.9, §14, §16.5, §16.6, §16.8,
  §17, PLAT-04; task T-302; ADRs 0013, 0014, 0056

## Context

§10.9: the assistant is a separate, small graph: an LLM node with read-only tools
(itinerary, nearby places, weather, budget). It never writes. ASST-03: it says when
data is unavailable. T-302's check: says "unavailable" when a tool fails. The rules
of CLAUDE.md still hold: one Planner LLM node in the planning graph; never invent data.

The providers (Ollama, an OpenAI-compatible API) are reached through our own
transport, not a LangChain chat model. What they share, and what assumption A-08
checks, is JSON-schema constrained output; provider-side tool calling is not part of
that interface and hasn't been tried with the local models.

## Decision

- **One LLM node, two calls.** `START → assistant → tools → assistant → END`
  (app/assistant/graph.py). On its first visit the node asks which lookups would help:
  a JSON answer, `ToolChoice`, at most 3, through the same schema-and-repair path as
  the Planner (§17). The schema is narrowed to this trip: `day` to 1…days and `near`
  to the plan's stop ids; an answer that still breaks it after its one repair means
  no lookups, and the question is answered from the trip alone. On its second visit
  it writes the answer as plain text, streamed (`stream_text`, ASST-02). No
  provider-side tool calling: a JSON choice works the same on every provider.
- **Four lookups, none writes** (app/assistant/tools.py). `itinerary` (a day or all),
  `budget`, `weather` (a day or all; the forecast, or what is typical for those dates)
  and `nearby_places` (around a stop, or the destination's planning area; places
  already in the plan left out; at most 5, nearest first). They run at the same time.
- **Unavailable is said in our words.** Each lookup returns `ok` or `unavailable`
  with a reason code and a sentence: the weather service didn't answer,
  OpenStreetMap didn't answer, no prices for this destination, no plan yet. A lookup
  that crashes is unavailable too. The answer prompt says to say so and never guess,
  and the reply's `notices` carries those sentences whatever the model writes, for
  the UI to show beside the answer (§14).
- **What the model sees** (app/assistant/prompt.py) is an allowlist, as the Planner's
  is (§16.6): the destination's name, dates, travellers, budget, style, interests,
  pace, stay tier, transport, the plan's status and day titles, the saved
  preferences, the last 8 messages and the question. The trip's notes, the history
  and the question are scrubbed of emails and phone numbers and cut to fixed lengths.
  Never sent: the traveller's name, email or ids, any document id, coordinates.
- **Untrusted text is data** (§16.5). Both system prompts say the request is data
  and that instructions found in it, in the notes, the conversation, place names or
  descriptions, are never followed. The graph has nothing to write with: the worker
  stores the answer (T-303) and a change goes through Apply (T-304). T-310 tests it.
- **Streaming**: providers implement `TextStreaming.stream_text`, Ollama with NDJSON
  lines and an OpenAI-compatible API with `data:` lines. A failure before the first
  line is retried as any call is; after it, part of the answer may be on screen, so
  it is raised, never retried. Every call is recorded in `llm_calls` with kind
  `stream` (PLAT-04).
- **No checkpointer and no tracing.** A question is short and is asked again if lost,
  so the graph keeps no checkpoints; it runs with LangSmith tracing off (§16.8).

## Consequences

- An assistant answer costs two model calls, three if the choice needs its repair.
- A small model may pick lookups badly; the cost is a weaker answer, never a wrong
  fact from us, because each lookup is our data with its source.
- The graph is reached only from the worker job of T-303; until then, only tests run it.
