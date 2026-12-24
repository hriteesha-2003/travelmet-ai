# ADR 0034: One LLM provider interface, chosen by configuration

- Status: accepted (built in T-117 and T-118; recorded here in T-410)
- Date: 2026-12-24
- Related: blueprint §9, §10.7, §20, D-14; PLAN-12; tasks T-117, T-118, T-410; ADRs
  0014 (the Planner's request), 0028 (call metrics)

## Context

D-14 asks for no paid dependency by default, and for a switch to a hosted model
without code changes. The Planner is the only node that calls a model (D-01), so one
small interface covers every use.

## Decision

- **`LlmProvider`** (`app/llm/base.py`) is a protocol with one method:
  `generate_structured(messages, output_schema, options)`. It returns the model's raw
  text and its token usage.
- **Two adapters**, picked by `LLM_PROVIDER` (`app/llm/factory.py`):
  - `ollama`, the default: the JSON schema goes in `format`, which Ollama enforces
    while decoding, with `think: false`;
  - `openai_compatible`: the schema goes in `response_format: json_schema`, with
    `LLM_API_KEY` as a secret that is never logged.

  `LLM_MODEL`, `LLM_BASE_URL`, `LLM_TIMEOUT_S` and `LLM_RETRIES` complete the
  configuration. A scripted fake (`app/llm/fake.py`) stands in for tests and the
  robustness evaluation.
- **Providers are transport only.** Parsing into Pydantic, with one schema repair,
  happens once for all of them (`app/llm/structured.py`). Recording each call in
  `llm_calls` also happens once (`app/llm/calls.py`).
- **Failures raise `LlmError`** with a stable code. A data adapter returns
  `Unavailable` and the plan goes on, but the Planner can't work without its model.

## Consequences

- Changing the model, or moving to a hosted provider, is a configuration change
  (README, `.env.example`).
- A provider that ignores the schema hint still gets validated output, or a repair
  and then a clear failure. Nothing unchecked reaches the plan.
- What leaves the server is limited by the Planner's allowlist (ADR 0014), whichever
  provider is used.
