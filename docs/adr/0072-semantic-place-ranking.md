# ADR 0072: Ranking places by meaning, with embeddings kept in MongoDB

- Status: accepted
- Date: 2026-12-27
- Changes: the candidate score of §10.2 (app/planning/rules.py)
- Related: PLAN-03, DATA-02, PERS-02; ADR 0006; tasks T-114, T-307

## Context

A place's score was 0.7 × interest match (its OpenStreetMap tags mapped to the trip's
interests) + 0.3 × closeness. Nothing said how well known a place is or how close its
description is to the trip. The recorded Kolkata and Jaipur demo trips show it: markets,
a station food plaza and two McDonald's outranked the cities' famous sights.

The owner asked for vector search. A trip ranks a few hundred places, so cosine
similarity in code takes milliseconds: a vector database (Qdrant, Atlas Vector Search)
would add a service and memory to a 16 GB machine for no gain at this size. The owner
chose "embeddings, no new database".

## Decision

- **Score** = 0.45 × interest match + 0.2 × semantic match + 0.2 × notability
  + 0.15 × closeness (+ PERS-02's learned signal).
  - Semantic match: the cosine of the trip ("Places for a cultural trip to Jaipur:
    history, food.") and the place (its name, kind and describing tags), scaled to 0–1
    across the trip's places. The traveller's notes are never embedded.
  - Notability: 1 with a `wikidata` or `wikipedia` tag, ½ for `tourism=attraction` or a
    heritage tag, else 0.
- **Model**: `EMBED_MODEL`, default `nomic-embed-text` (137M parameters, 768 dimensions,
  274 MB) on the Planner's provider, with its `search_query:` / `search_document:`
  prefixes. Ollama's `/api/embed`, or `/embeddings` on an OpenAI-compatible API.
- **Store**: collection `embeddings`, one document per (model, text) keyed by their
  SHA-256, expiring after `EMBED_CACHE_DAYS` (180). The evaluation keeps them in memory.
- **Failure**: when the model doesn't answer, places are ranked without the semantic
  term, and the step logs `ranked_without_meaning`. Planning never fails for it.

## Consequences

- No new service and no new Python package. Ollama holds a second, small model
  (`OLLAMA_MAX_LOADED_MODELS=2` avoids swapping it with the Planner's).
- This is not an LLM node: the embedding model writes nothing a traveller sees, and the
  Planner, critic and budget are unchanged.
- The final evaluation measures this ranking (the runner uses it, and names the model in
  the results); the M2 baseline does not.
- On this network `ollama pull` refused the registry's NAT64-mapped redirect; the model
  was fetched with curl, checked against the manifest's digests and imported with
  `ollama create`. Elsewhere, `ollama pull nomic-embed-text`.
