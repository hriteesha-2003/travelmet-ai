# The walkthrough (T-410, AC-27)

The script for the walkthrough video (§20.1). The public demo shows it next to the seeded
trips, because live planning is off there. Part 1 is the 2-minute video of the M2
deliverable: one trip, from search to approval. Part 2, about 1:30, shows what M3 to M5
added: editing, versions, the assistant, ratings and sharing.

The video isn't recorded yet. This page is what to record.

## Before recording

- Run the stack locally with Ollama (README, "Run it locally"), and seed the
  destinations.
- Set `CONTACT_EMAIL` in `.env` to your own address. Without it Wikimedia limits the app
  to about ten requests a minute, and most stops lose their photo (ADR 0069).
- Plan one Jaipur trip beforehand, so a finished plan is ready to show. On a CPU the
  AI step takes minutes, so record the live part with a trip you start on camera,
  and cut while it waits.
- Use a 1280 × 800 browser window at 100% zoom, with the system font size at its
  default.
- Use a fresh account with a neutral name. Show no real email.

## Part 1: one trip (about 2:00)

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:12 | The landing page: the destination cards, then type "Jaipur", pick dates and travellers, and search. | "Travelmet plans trips of one to seven days, and shows where every fact came from." |
| 0:12–0:30 | Sign up. Onboarding asks one question at a time: travel style, interests, budget, stay, getting around, pace. Create Trip opens filled in from those and from the search; the summary shows the trip as Curated. Save, then plan. | "One AI step arranges the days. Everything around it is ordinary code: places from OpenStreetMap, routes, weather, exchange rates and the budget." |
| 0:30–0:45 | The planning page: stages appear as they run. Cut the wait. | "Each stage reports as it runs. If a service is down, the plan says so instead of guessing." |
| 0:45–1:10 | The proposal. Scroll day 1: times, travel legs, "why" lines, a stop's Wikipedia excerpt and Commons photo with their credits. Open a source badge on an opening time and on a price. | "Every value has a source and a date. What we couldn't find says 'Unavailable', and it's never counted as zero." |
| 1:10–1:25 | A critic callout, or the "needs review" panel, on a plan that has one. | "Before you see it, a deterministic checker tests opening hours, travel time, meals and budget. It fixes what it can, and flags the rest." |
| 1:25–1:40 | The map: pins in day colours, then one dashed "approximate" line if any. Then the budget view: the total, its range, and the lines with their formulas. | "Routes and totals are calculated, not generated. An estimated line is labelled." |
| 1:40–1:52 | Point at **Request changes** beside Approve, then approve the plan. The trip shows Approved. | "Nothing is final until you approve it. Or you say what should change, and on which days." |
| 1:52–2:00 | "Model calls" under a finished plan: calls, tokens and time. | "And every model call is recorded, with its tokens and time." |

## Part 2: after the first plan (about 1:30)

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:15 | Edit a stop: change its time and pin it. Move another with the keyboard, and remove a third. The budget changes at once. | "Edits are ordinary code. The budget is worked out again on the spot, with no AI call." |
| 0:15–0:30 | **Replace with a nearby place** on one stop. Then **Plan day 2 again**: the pinned stop stays where it was. | "Planning a day again leaves the other days, and anything pinned, as they were." |
| 0:30–0:45 | Version history: what changed between two versions. Restore the earlier one: it comes back as a new version. | "Every version is kept. Restoring makes a new one, so nothing is lost." |
| 0:45–1:05 | The assistant: ask whether it will rain on day 2, then ask it to take a stop out of day 2. It proposes removing one; press Apply, and a new version appears. | "The assistant reads this trip, and says when it doesn't know. It only suggests: a change happens when you press Apply." |
| 1:05–1:15 | A thumbs-down on one stop. Then **What we've learned**, from the profile: one rating has changed nothing. | "One rating changes nothing. Two that agree do, and you can see and clear what was learned." |
| 1:15–1:30 | **Share or export**: create a link and open it in a private window, read-only. Then **Save as PDF** and **Add to calendar (.ics)**. Back in the dialog, **Stop sharing**: the link now says it doesn't work. | "A shared plan is read-only, shows nothing private, and stops working when you say so." |

## After recording

- Add captions: the narration as text, for viewers without sound.
- Check that nothing personal is on screen: account name, email, browser profile,
  bookmarks.
- Link the video from the landing page's demo area and from the README.
