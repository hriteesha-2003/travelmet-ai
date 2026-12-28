# ADR 0030: Accessibility checks and fixes on the P0 screens

- Status: accepted
- Date: 2026-12-24
- Related: blueprint NFR-007, §14 (screens and tokens), §18 test strategy
  ("axe (in Vitest) + checklist"); task T-406

## Context

T-406 asks for an accessibility pass on the P0 screens: S1, S2, S4–S9 and S14. Its
check is "Automated checks: zero serious issues; keyboard checklist passes". The
target is WCAG 2.2 AA.

Before T-406 there was no automated checker. `tokens.test.ts` checked a hand-written
list of colour pairs. The first axe run over every screen found:

- **critical:** the destination combobox claimed an open list that wasn't rendered.
  cmdk 1.1 always sets `aria-expanded="true"` and `aria-controls`.
- **serious:** the trip list's loading skeleton was a `<div aria-label>` with no role.
- **moderate:**
  - the time-slot sections were region landmarks named Morning, Afternoon and Evening,
    repeated every day;
  - the create page's phone bar sat outside every landmark;
  - an unknown address showed React Router's built-in error screen.

Checking contrast from the tokens found three more problems:

- Inactive dashboard tabs were ink-900 at 60%: 4.0:1 on muted.
- Hero and sign-in text in teal-50 dropped to 4.0:1 where it crossed the decorative
  circles.
- The focus ring was teal at 50%: 2.1:1 on paper, below the 3:1 WCAG 1.4.11 asks for
  buttons, chips and cards.

## Decision

1. **axe-core in Vitest, no wrapper.** axe-core is a devDependency (approved). The
   helper is `src/test/axe.ts`.
   - `src/a11y/p0-screens.a11y.test.tsx` renders the real routes against the fake API.
   - It covers each P0 screen in the states people meet: errors showing, the
     destination list open, loading, in progress, ready, failed, rate limited, expired
     session and 404.
   - It asserts no violations of any impact. That is stricter than T-406's "no serious".
2. **Contrast from the tokens.** jsdom computes no layout or cascaded colours, so axe's
   contrast rules are off. `tokens.test.ts` instead checks:
   - every text pair the code uses, including translucent layers, which it blends;
   - non-text pairs at 3:1: focus, and the check icon;
   - a source scan, which fails if any `text-*` colour class, or an opacity such as
     `/60`, hasn't been checked.
3. **Fixes:**
   - **Combobox:** a layout effect keeps `aria-expanded` and `aria-controls` true to
     whether the list is shown.
   - **Loading skeleton:** it becomes `role="status"`, like the other skeletons.
   - **Time slots:** each becomes `role="group"`, named by its heading, inside its day.
   - **Phone bar:** it moves inside `<main>`.
   - **404:** a "Page not found" page with links home and to the trips.
   - **Inactive tabs:** ink-600, 6.2:1.
   - **Hero and sign-in text:** white, 4.6:1 or more.
   - **Focus:**
     - A global `:focus-visible` outline: 2px solid teal-600 with a 2px offset. It
       applies to anything without its own focus style.
     - Solid rings where a control has no solid focus border: buttons, chips, cards,
       the stepper and source badges.
     - Buttons get a 2px offset, so the ring stands clear of a teal fill.
     - Tab panels lose `outline-none`, so their focus shows.
   - **Skip link:** "Skip to main content" is the first Tab stop on every page and
     moves focus into `<main id="main">` (WCAG 2.4.1).
4. **The keyboard half is a checklist**, in `docs/accessibility.md`. It is run by hand
   in a real browser before each release, and its results are recorded there. jsdom
   has no real Tab order, focus rendering or layout, so a unit test can't stand in for
   it.

## Consequences

- Through `npm test`, CI now fails on any axe violation on a P0 screen, a contrast
  regression, or an unchecked text colour.
- Focus is more visible everywhere, and buttons show a ring with a gap. That is a
  deliberate visual change from the shadcn default.
- The checklist has not been run in a browser yet. T-406's keyboard half stays open
  until someone runs it and records the result. It belongs before the first deploy
  (T-409).
- axe in jsdom can't see what only layout shows:
  - focus hidden under the sticky review bar or the phone bar;
  - reflow at 320 px;
  - target sizes.

  The checklist covers the first two, and T-407 (responsive) covers reflow.
