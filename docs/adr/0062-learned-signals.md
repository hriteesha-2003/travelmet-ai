# ADR 0062: Learned signals in research scoring

- Status: accepted
- Date: 2026-12-25
- Related: blueprint PERS-02, D-16, §10.2 (load context: "P2: feedback signals"),
  §16.5, §16.6; task T-307; ADRs 0061

## Context

PERS-02: signals aggregated by category, applied only after two or more consistent
ratings. D-16: feedback signals are applied after 2+ consistent ratings and are
reviewable (the "What we've learned" page, T-308). There is no inferred profile in V1.
T-307's check: one rating changes nothing, and two consistent ratings do.

## Decision

- **The category is the kind of place** (museum, fort, marketplace, restaurant…): the
  kinds research already scores by. Stop ratings carry it since T-306 (ADR 0061).
- **What counts.** Only stop ratings with a kind count. A rating counts only when it is
  about the place itself: no reason, "fits my interests" or "not my interest". "Too
  far", "too expensive", "wrong information" and "good value" are about distance,
  price or our data. Each place counts once, by its newest rating: the same fort rated
  in two versions of a plan is one fort.
- **When a signal is learned.** At least two different places of a kind are rated the
  same way, and none of that kind the other way. Ratings that disagree teach nothing,
  and one rating changes nothing.
- **How it is applied.** `load_context` reads the user's newest 500 stop ratings and
  puts the kinds in the plan's context (`more_of`, `less_of`). Research adds
  SIGNAL_WEIGHT (0.15) to the score of a liked kind and takes it from a disliked one.
  The score is otherwise 0.7 × interest match + 0.3 × closeness, from 0 to 1. That
  reorders places of similar merit, and decides which make the pools. Nothing is
  removed: a disliked kind can still be planned.
- **What the model sees.** Nothing new. Signals change which candidates are offered,
  not the Planner's payload, so the payload allowlist (PLAN-16) is unchanged (§16.6).
  Evaluation runs have no ratings source and plan without signals.
- **Regenerations** use the same signals: they load the context the same way.

## Consequences

- A rating's effect shows in the next plan, not the current one.
- Two consistent ratings are a deliberate, explainable bar. T-308 shows each learned
  signal with the places behind it, and clears them.
- The weight is a starting value. The evaluation harness can measure it once ratings
  exist in a real deployment.
