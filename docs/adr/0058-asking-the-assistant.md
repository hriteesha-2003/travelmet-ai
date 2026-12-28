# ADR 0058: Asking the assistant: a job, streamed events and the chat limit

- Status: accepted
- Date: 2026-12-25
- Related: blueprint ASST-02, PLAT-09, §9 (worker), §11.1 `jobs`, §12.2, §13, §16.2,
  §16.3, §20.1; task T-303; ADRs 0012, 0050, 0056, 0057

## Context

§12.2: `POST /trips/{id}/assistant/messages` sends, and the answer streams. §9 runs
the assistant's workflow in the worker, and §11.1 lists `assistant` among job types.
PLAT-09: a chat limit per user, by default 30 messages an hour. T-303's check:
tokens render progressively; 429 over the limit.

## Decision

- **A question is a job.** The endpoint saves the question in the chat and queues an
  `assistant` job, then answers `202 {job_id, message}`. The browser follows the job
  as it follows a plan: `GET /jobs/{id}/events`, with replay after `Last-Event-ID` and
  polling as the fallback (ADR 0012). Nothing new carries the stream, and an answer
  survives a dropped connection or a reload: the last question names its job.
- **The answer in pieces.** The worker writes the answer as `assistant.delta` events,
  `data.text` the next piece. Pieces are batched (about 48 characters, or a quarter
  of a second since the last), so a fast model doesn't write hundreds of events and a
  slow one shows each word as it comes. Lookups write `node.progress` ("Looking at the
  weather"). `job.succeeded` carries the saved reply.
- **The chat limit**: `CHAT_LIMIT` questions per user per `CHAT_WINDOW_S` (30 an hour),
  across all their trips, in the same sliding window as the other limits (§16.3):
  429 `rate_limited` with `Retry-After` and a sentence saying when. A question refused
  for another reason doesn't count. `LLM_DAILY_GENERATION_CAP=0`, no model calls on
  this server, also switches the assistant off (503 `assistant_off`); a cap above 0
  counts plans only. The demo account asks only when it may plan (§16.2).
- **One job per trip, of any kind.** The assistant shares the one-active-job index:
  while a plan is made the assistant waits, since the plan is about to change, and
  while it answers, planning and review wait. The 409 `job_active` names the job's
  type, so the planning screen doesn't follow an answer, and the chat follows one
  already being written instead of failing. Changing the index to leave answers out
  would need it dropped and rebuilt on every existing database.
- **An answer never touches the trip.** An assistant job doesn't set `planning` and
  isn't the trip's `active_job_id`; ending it, even as lost, leaves the status alone.
  It can't be cancelled (409 `job_not_cancellable`): it is short.
- **Failures are said in the chat.** If no answer can be written (no model, a
  timeout, a crash), the worker saves a reply with our sentence and `failed: true`,
  so a question never sits unanswered; failed replies aren't sent to the model as
  history. A worker crash isn't retried: part of the answer may be on screen. If the
  queue is down, the question is taken back out and the user gets 503.

## Consequences

- A long local answer (a CPU model can take a minute) holds the trip: approving or
  planning in that time answers 409 with the assistant's own message.
- Deleting a trip or the account while an answer is written answers 409 as it does
  during planning (with the planning wording).
- Each answer writes its pieces to `job_events`, which expire with the job after
  30 days; the reply itself stays in the chat (ADR 0056).
