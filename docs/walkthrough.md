# The 2-minute walkthrough (T-410)

The script for the walkthrough video (§20.1, M2 deliverable). The public demo shows it
next to the seeded trips, because live planning is off there.

The video isn't recorded yet. This page is what to record.

## Before recording

- Run the stack locally with Ollama (README, "Run it locally"), and seed the
  destinations.
- Plan one Jaipur trip beforehand, so a finished plan is ready to show. On a CPU the
  AI step takes minutes, so record the live part with a trip you start on camera,
  and cut while it waits.
- Use a 1280 × 800 browser window at 100% zoom, with the system font size at its
  default.
- Use a fresh account with a neutral name. Show no real email.

## Shots (about 2:00)

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:12 | The landing page. Type "Jaipur", pick dates and travellers, then search. | "Travelmet plans trips of one to seven days, and shows where every fact came from." |
| 0:12–0:30 | Create Trip, filled in from the search. Pick interests and the pace. The live summary updates. Save, then plan. | "One AI step arranges the days. Everything around it is ordinary code: places from OpenStreetMap, routes, weather, exchange rates and the budget." |
| 0:30–0:45 | The planning page: stages appear as they run. Cut the wait. | "Each stage reports as it runs. If a service is down, the plan says so instead of guessing." |
| 0:45–1:10 | The proposal. Scroll day 1: times, travel legs, "why" lines. Open a source badge on an opening time and on a price. | "Every value has a source and a date. What we couldn't find says 'Unavailable', and it's never counted as zero." |
| 1:10–1:25 | A critic callout, or the "needs review" panel, on a plan that has one. | "Before you see it, a deterministic checker tests opening hours, travel time, meals and budget. It fixes what it can, and flags the rest." |
| 1:25–1:40 | The map: pins in day colours, then one dashed "approximate" line if any. Then the budget view: the total, its range, and the lines with their formulas. | "Routes and totals are calculated, not generated. An estimated line is labelled." |
| 1:40–1:52 | Approve the plan. The trip shows Approved. | "Nothing is final until you approve it." |
| 1:52–2:00 | "Model calls" under a finished plan: calls, tokens and time. | "And every model call is recorded, with its tokens and time." |

## After recording

- Add captions: the narration as text, for viewers without sound.
- Check that nothing personal is on screen: account name, email, browser profile,
  bookmarks.
- Link the video from the landing page's demo area and from the README.
