# ADR 0033: Every factual value is {value, source}

- Status: accepted (built in T-112; recorded here in T-410)
- Date: 2026-12-24
- Related: blueprint §8.1, §8.2, §11.4, D-08; DATA-09; tasks T-112, T-410; ADR 0022
  (honest-data components)

## Context

The product's promise is that nothing in a plan is made up (§8.1). A rule that
reviewers have to remember breaks the first time someone forgets it. D-08 asks for
the rule to be enforced by validators, so dishonest data can't be stored at all.

## Decision

`app/core/provenance.py` defines the shapes every factual field uses:

- **`SourceRef`:** where a value came from:
  - its type (`osm`, `curated`, `cost_index`, `api_live`, `derived`, `user_input`,
    `llm_generated` and a few more);
  - its status (verified, estimated, forecast, historical, unavailable);
  - name, URL, retrieval and review dates, confidence, licence and attribution;
  - for a calculated value, its `inputs`;
  - for a missing one, its `reason`.
- **`Sourced[T]`** pairs a value with its source. **`Fact[T]`** is for names, prices,
  distances and weather. **`Prose`** is for "why" lines and day titles.

The validators reject, at construction time:

- an `llm_estimate` source anywhere. The type exists in the schema but is refused in
  V1;
- a `Fact` sourced `llm_generated`. The model may write prose, never facts;
- `Prose` from anything but the model or a `derived`/`curated` template line;
- an unavailable source without a reason, or whose type and status disagree;
- a value with an unavailable source, or a null value without one.

## Consequences

- The API and the worker build versions from these models, so a version holding an
  invented or unexplained value fails validation before it's stored.
- The OpenAPI spec carries the same shape, so the web types have it too. The
  honest-data components (ADR 0022) render every status, unavailable included.
- Totals take only available values, and they say how many lines they left out
  (ADR 0021).
- Adding a new data source means adding its type here, on purpose.
