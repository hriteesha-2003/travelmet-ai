# ADR 0014: The Planner's request, notes scrubbing, and rejecting unknown ids

- Status: accepted
- Date: 2026-12-23
- Related: blueprint §10.2, §10.3, §10.4, §10.5, §16.4, §16.5, §16.6, §17, §S6;
  PLAN-03, PLAN-04, PLAN-05, PLAN-11, PLAN-16; task T-123; evaluation cases E14, E15,
  E25, E30; ADR 0013

## Context

T-123 adds the Planner, the graph's one LLM node (PLAN-03). It must choose only from
the candidates, by id (PLAN-04). It must give each stop a "why" tied to a trip
interest (PLAN-11). And it must send no personal data, with notes scrubbed of emails
and phone numbers (PLAN-16). §10.3 shows the request and the answer, and §16.6 lists
what may be sent. T-123's check: unknown ids are rejected, and the payload test
passes.

## Decision

### The request (`app/planning/prompt.py`)

- **The payload is a Pydantic model with `extra="forbid"`** at every level (trip,
  rules, day, sight, meal), so the allowlist lives in one place. A test asserts the
  exact field set of every request, including the repair call (§16.6).
- **Sent**: the destination's public name, days, travellers, pace, style, interests,
  the scrubbed notes; the day window (09:00–21:00, §10.3), stop and minute limits;
  and per day its date, a weather hint, the cluster's sights (id, name, kind,
  interest tags, visit minutes, cost band, OSM opening hours, indoor) and places to
  eat (id, name, kind, cuisine).
- **Not sent**: the user's name, email or id, the trip, job and thread ids,
  coordinates, the budget, prices, and any other field of the trip document. §16.6
  allows a "budget band", but the Planner doesn't need one: budget is the critic's
  check (§10.4), and each sight's cost band already steers it towards cheaper choices.
- **Candidate caps** (§10.5): at most 12 sights and 6 places to eat a day, the
  cluster's best (T-122). Map text is put on one line and cut to 100 characters
  (names, opening hours, cuisine; §16.4).
- **The notes are one JSON string field**, and the system prompt says that notes and
  place names are data, not instructions (§16.5). JSON encoding keeps a note like
  `"}], "days": []` inside its field (E14).
- **Derived hints** are rules, not facts. Each uses only sourced values:
  - weather hint: the day's summary, temperature range and rain chance, labelled
    "forecast:" or "typical for the date:". It is omitted when weather is
    unavailable.
  - cost band: the entry fee measured in the destination's own lunch price for the
    trip's meal tier. Free; "low" up to 1 lunch; "medium" up to 3; "high" above. The
    band is "unknown" without both prices (Map-only trips, missing fees). The higher
    of the domestic and foreign fee is used, as ADR 0013's resident question is still
    open. A lunch keeps the band currency-free.
  - indoor: OSM's `indoor` tag, else a kind table. Museums, galleries, aquariums,
    malls and places of worship are indoor; parks, gardens, viewpoints, monuments
    and ruins are outdoor. Forts, palaces, tombs and markets are partly both, so
    unknown.

### Notes scrubbing (`app/planning/privacy.py`)

- Emails become "[email removed]" and phone numbers "[phone removed]". Control
  characters become spaces, and the text is cut to 500 characters.
- A phone number is an optional "+" and 8–15 digits, in groups split by spaces, dots,
  dashes or brackets. Calendar dates and clock times are set aside first, so they are
  kept and can't join a neighbouring number.
- **Accepted trade-off**: a price range written as digits ("1500-2000") is removed
  too. Losing a few words of a note costs less than sending a phone number.
- The user's name is not looked for in the notes. The form already tells users not
  to include personal details (§16.6). Matching names would need the user record in
  the worker, and would miss most real cases anyway.

### Unknown ids (PLAN-04)

- **They are rejected when the answer is read.** `DraftSlot.place_id` checks the
  request's offered ids, passed as Pydantic's validation context. The structured-output
  helper (T-118) gained a `validation_context` argument for this. So an unknown id
  fails the answer and triggers the attempt's one schema repair. The repair names
  the field path (`days.0.slots.1.place_id`), never the value. If the repair fails
  too, the attempt fails `llm_invalid_output` (§17, E25).
- "Unknown" means not offered in this request. A researched place that no day's list
  offered is unknown as well.
- **The output schema narrows `place_id` to the offered ids**, `why_tag` to the
  trip's interests, and `day` to the trip's days. A provider that enforces schemas
  (Ollama) can't produce an unknown id at all. Python still checks, because hosted
  providers may ignore the schema.
- A why tag outside the trip's interests is not rejected here. It is only a warning
  in §10.4, which the critic replaces with a template line (T-124). The schema enum
  steers the model; it doesn't cost a repair.
- Stored drafts are rebuilt without a validation context, so the checkpointer's
  round trip skips the check. The critic's invalid-id check (T-124) runs on every
  draft again, including drafts made by auto-fix and revisions.

### The node

- `planner` runs after `cluster_days`. It makes attempt 1 at temperature 0.2. It
  stores the validated answer with its attempt number, whether it was repaired, and
  the provider and model (for the version's `generation` record, T-125). Revisions
  (attempts 2 and 3) came with the critic in T-124 (ADR 0015).
- Stage wording follows §S6: "Drafting your itinerary", then "Draft ready".
- Model failures: `step` now reports an `LlmError` on the stage row with the same
  code and message the job gets. Transport failures give `llm_unavailable`
  (E30); an answer that broke the schema twice gives `llm_invalid_output`. The codes
  and messages live in `app/planning/workflow.py`, shared with the job runner.
- The placeholder failure after the last node is renamed `save_not_ready`, because
  the Planner now runs.

## Consequences

- Every generation now calls the configured model: a worker needs Ollama (or the
  hosted provider) reachable. Unit and graph tests use `FakePlanner`
  (tests/unit/planning_fakes.py), which answers from the request it receives.
- A run leaves 7 checkpoint documents (input, start and one per step).
- Changing what the Planner sees means changing the payload models and the
  allowlist test together. The test fails if a field appears that it doesn't list.
- T-124 (ADR 0015) re-plans only the affected days, passing the issue list as a
  structured `issues` field. An answer that breaks the schema twice now uses up its
  attempt instead of failing the job at once; the job fails `llm_invalid_output`
  only when no attempt gave a draft (E25).
