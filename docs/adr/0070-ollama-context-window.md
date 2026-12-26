# ADR 0070: Asking Ollama for a context window that holds the Planner's prompt

- Status: accepted
- Date: 2026-12-26
- Related: blueprint §10.7, PLAN-12, assumptions A-08 and A-09; tasks T-117, T-402;
  ADR 0068

## Context

On 2026-12-26 the evaluation's recording (T-402) ran here for the first time with a
model: Ollama 0.40.25 and `qwen3:4b` (Q4_K_M) on an Intel Core i5-8350U with 16 GB and no
GPU. Ollama's log showed `n_ctx_slot = 4096` and, for the first two Planner calls:

- `truncating input prompt limit=2050 prompt=4445` (E01, Kolkata, 3 days);
- `truncating input prompt limit=2050 prompt=6258` (E02, Kolkata, 1 day).

Each prompt was cut to 2,050 tokens, its first 4 and its last 2,046. The model planned
without most of its instructions and candidates. Ollama returns no error when it does
this: the only signs are the warning in the server's log and a low `prompt_eval_count`
in the reply, which the app records as the call's input tokens.

Ollama chooses its default window from the GPU's memory, and with no GPU it chose
4096 tokens. Nothing asked for more: not the adapter (T-117), `docker-compose.yml`,
`.env.example` or the README. The M0 speed spike did, for this reason:
`spikes/model_speed.py` sends `num_ctx: 8192`, with the comment "Ollama's 4096 default
could silently cut a full-size prompt". The adapter didn't carry it over.

## Decision

- The Ollama adapter names the window on every request, structured or streamed:
  `options.num_ctx` is `LLM_CONTEXT_TOKENS`, by default 16384. Set it empty to leave
  the choice to the server (`OLLAMA_CONTEXT_LENGTH`).
- 16384, not the spike's 8192: the larger prompt measured, 6,258 tokens, would leave
  under 2,000 tokens for the reply in 8192. A revision's prompt also carries the
  previous draft and the critic's issues. The evaluation records every call's input
  and output tokens, so the size can be checked against real runs.
- Hosted providers are unchanged: their window is the model's.

## Consequences

- The KV cache grows with the window. Measured here for `qwen3:4b` at 16,384 tokens:
  1,224 MiB with an 8-bit cache (`OLLAMA_FLASH_ATTENTION=1`,
  `OLLAMA_KV_CACHE_TYPE=q8_0`), so about 2.3 GiB with Ollama's default 16-bit cache.
  With the model's 2.5 GB, the README's "about 8 GB of free memory" still holds. With
  less, the 8-bit cache halves it. A smaller `LLM_CONTEXT_TOKENS` saves memory, but
  risks cutting prompts again.
- Every request sends the same value, because Ollama loads the model again when the
  window changes.
- The final evaluation compares with the M2 code, which sends no `num_ctx` (ADR 0068).
  Both runs therefore use a server started with `OLLAMA_CONTEXT_LENGTH=16384`, so
  the window is the same and the code is still the only difference.
  [architecture.md](../architecture.md#evaluation) gives the server's settings.
