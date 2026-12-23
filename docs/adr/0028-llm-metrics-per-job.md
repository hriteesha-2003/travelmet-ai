# ADR 0028: LLM call metrics per job and per evaluation run

- Status: accepted
- Date: 2026-12-23
- Related: blueprint PLAT-04, NFR-011, §11.1, §12 (`llm_calls`), §19.3; task T-403;
  ADR 0027 (the evaluation report)

## Context

T-117 records one `llm_calls` document per model call: job, node, kind, attempt,
provider, model, input and output tokens, latency and outcome. PLAT-04 also asks that
the calls be "viewable per job". T-403 asks for "LLM metrics summary per job and per
evaluation run". Its check is "Tokens and latency visible per job".

The §11 API table has no endpoint for this, and nothing in the product showed the
calls. The evaluation report (T-402) listed each run's Planner calls but did not add
them up.

## Decision

1. **One summary, used in both places.** `app/llm/metrics.py` defines `LlmSummary`
   and `summarise(calls)`. The summary holds: the number of calls; how many the model
   answered (`ok`, `invalid_output`, `truncated`); the count of each outcome; input and
   output tokens; the number of calls with no token count; total time; and p50 and p95
   call latency (nearest rank). The job endpoint and the evaluation report both call
   `summarise`, so a job's figures and a run's mean the same thing.
2. **Tokens are only what the provider reported.** A call missing either count adds
   nothing to the sums and is counted in `calls_without_tokens`. The page says "not
   reported" for that call. When no call reported tokens, the summary line says
   "tokens not reported" instead of "0 tokens". No count is estimated.
3. **`GET /api/v1/jobs/{job_id}/llm-calls`**, added to §11's job endpoints, returns
   `{job_id, calls, summary}`. Each call has: node, kind, attempt, provider, model,
   tokens, latency, outcome and time.
   - It follows router → service → repository. The service first reads the job with
     the caller's `user_id`, so another user's job gets the same `404 job_not_found` as
     a missing one.
   - Only then does it read `llm_calls` by `job_id`, through the `CallReader` protocol.
   - The records hold no prompt or answer text and no personal data (§16.9), so the
     owner can see them all.
   - The route is in the security route inventory as user-owned.
4. **The planning page (S6) shows the calls once the job has ended**, whatever the
   outcome, under the outcome panel. It is a native `<details>`, collapsed. Its summary
   line reads "Model calls: 2 calls · 2,400 tokens in, 750 out · 28.0 s". Opening it
   shows the model and a table of calls with attempt, kind, result, tokens and time.
   If the endpoint fails, the page says so in one quiet line, and the plan and its
   links are unaffected.
5. **The evaluation report** adds a "Model calls in this run (PLAT-04)" table to the
   quality section. It uses the same `summarise` over every quality run's Planner calls.

## Consequences

- Tokens and latency are visible per job in the API and on the planning page, and per
  run in `docs/eval-report.md`.
- The figures are only as complete as the provider's usage data. An
  OpenAI-compatible provider that omits `usage` shows "not reported". This is visible,
  not hidden.
- `llm_calls` expires after 90 days (§16.9). An older job then shows "No model calls
  are on record for this plan". That is true, but the figures are gone. If they need to
  last longer, the summary could be copied onto the job when it ends. Not done here.
- The endpoint is not paginated. One job makes at most 6 calls (AC-04).
