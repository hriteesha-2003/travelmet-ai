# Accessibility checks (NFR-007, T-406)

Target: WCAG 2.2 AA on the P0 screens. Those are S1, S2, S4–S9 and S14 (blueprint §14),
S3 onboarding (T-106) and S11 profile (T-309).

Each release needs both halves:

- **The automated half**, which runs with `npm test` in CI.
- **The keyboard half**, done by hand in a real browser before each release (§20
  release checklist).

## What runs automatically

| Check | Where | Bar |
| --- | --- | --- |
| axe-core (WCAG 2.0–2.2 A/AA and best practices) on every P0 screen, in the states people meet: errors showing, lists open, loading, failed, rate limited, expired session, 404 | `apps/web/src/a11y/p0-screens.a11y.test.tsx` | No violations of any impact. T-406 asks for none serious or critical. |
| Text contrast from the theme tokens, 4.5:1. This includes translucent layers: text over the hero circles, and badges on amber. | `apps/web/src/design-system/tokens.test.ts` | Every pair passes. |
| Non-text contrast, 3:1: the focus outline and rings, and the planning check icon | same | Every pair passes. |
| Every `text-*` colour class in the code has been checked | same | A new colour, or an opacity such as `text-ink-900/60`, fails until its pair is added. |
| The first Tab stop on a page skips to `<main>` | `p0-screens.a11y.test.tsx` | Focus lands on `main#main`. |
| The destination combobox reports its list as open only while the list exists | `destinations.test.tsx` | `aria-expanded` and `aria-controls` are correct. |
| Live regions for planning progress | `PlanningPage.test.tsx` | One polite update per finished stage. |

axe can't measure colour contrast in jsdom, which has no layout or cascaded styles.
For that reason the contrast rules are off in axe and checked from the tokens instead.
Reduced motion is handled in CSS: `prefers-reduced-motion` turns off animations and
transitions, and the map doesn't animate.

## Keyboard checklist

Use Chrome or Firefox with a mouse unplugged or untouched, at 100% zoom, and again at
200%. Use the demo account or a local account with one approved trip and one draft.
For every screen:

- [ ] Everything that can be clicked can be reached with Tab and used with Enter or
      Space.
- [ ] Focus is always visible: a teal outline or ring.
- [ ] Tab order follows the screen's reading order.
- [ ] No keyboard trap: you can always Tab on, or Escape out of popups.
- [ ] Nothing that has focus is hidden under a sticky bar or the bottom summary bar.

Then, per screen:

**S1 Landing**
- [ ] The first Tab shows "Skip to main content". Enter moves focus into the page.
- [ ] Use the search: type a city, then Arrow Down, Enter, the dates, travellers,
      budget and submit. All of it works from the keyboard.
- [ ] "Try the demo" and the footer links are reachable.

**S2 Log in / Sign up**
- [ ] Submit the empty form. Each error is announced and sits next to its field.
      Focus is not lost.
- [ ] After a refused log-in, the message is read out (role alert).

**S3 Onboarding**
- [ ] Each question's choices: Tab to them, Space or Enter to pick a chip, and Arrow
      keys within a radio group.
- [ ] After Next, Back or Skip, focus is on the new question's heading and a screen
      reader reads it.
- [ ] On the review, each Change button names its question ("Change pace").
- [ ] "Skip for now" is the first stop after the skip link.

**S11 Profile**
- [ ] Each section is a landmark named by its heading. Preferences use the same
      controls as onboarding.
- [ ] "Delete account…" opens a dialog: focus moves into it, Escape and "Keep my
      account" close it, and focus returns to the button.
- [ ] A wrong password is announced beside the field.

**S4 Dashboard**
- [ ] On the Upcoming / Drafts / Past tabs, Arrow Left and Right switch tabs. Tab then
      moves into the panel, and the panel's focus is visible.
- [ ] Each trip card's link and its "Plan the trip" button are reachable.

**S5 Create trip**
- [ ] Destination: type, use Arrow Up and Down through the results, Enter to choose,
      Escape to close. The coverage note is read after choosing.
- [ ] Dates: open the calendar from the keyboard and pick with the arrow keys and
      Enter. Escape closes it and focus returns to the field.
- [ ] Travellers: the stepper buttons work. Budget and currency: the input and the
      select work.
- [ ] Style and interests chips toggle with Space or Enter. The pace and stay cards
      move with the arrow keys.
- [ ] At phone width: "Review" opens the summary sheet with focus inside, Escape
      closes it, and Save is reachable.

**S6 Planning**
- [ ] Each finished stage is announced politely, once.
- [ ] On failure, "Try again" is reachable and starts a new job.
- [ ] When the plan is ready, "Review your plan" is reachable. "Model calls" opens and
      closes with Enter or Space.
- [ ] "Stop planning" is reachable while it runs; "Stopping after the current step…" is
      announced, then "Planning cancelled" with "Plan again" and "Back to the trip" (T-208).

**S7 Review**
- [ ] Approve and Reject are reachable in the sticky review bar, and the bar never
      covers the focused element.
- [ ] For a plan that needs review, the issues' callouts come before the "I understand
      these issues" checkbox, and the checkbox works with Space.
- [ ] "Request changes" opens a region named by its heading: the note's label, the day
      checkboxes (Space) and a missing note are read out; Cancel closes it (T-212).

**S8 Itinerary and S9 Budget**
- [ ] The Itinerary, Map and Budget buttons say which is pressed.
- [ ] Day links jump to the day, with its heading in view.
- [ ] Source badges show their tooltip on focus, and Escape hides it.
- [ ] Map: the day filter buttons work. The map pans with the arrow keys and zooms
      with + and −.
- [ ] Budget: the table is read with its headers.
- [ ] Edit stop: the form is announced by the stop's name. Remove asks first. After
      Save or Cancel, focus returns to "Edit stop" (T-202).
- [ ] Reorder: on a stop's handle, Space picks it up, the arrows move it (across days
      too) and each place is read out. Space drops it, Escape cancels. Dragging with a
      mouse or a finger works, and "Move to" in the editor does the same in one click (T-203).
- [ ] A stop's photo has alt text; its Wikipedia and Commons credits are links that say
      they open another site (T-207).

- [ ] "Edit trip" opens the trip form with its values; "Delete trip" opens a dialog
      with focus inside, "Keep the trip" and Escape close it (T-210).
- [ ] The stepper's − and + never submit the form they sit in (T-210 fix).

**S12 Version history**
- [ ] "Version history" in the trip header is reachable. Each version is a list item
      with its heading, origin and what changed read in order.
- [ ] "Restore version N" asks first; "Keep the current plan" returns to the button.
      A refusal is announced (T-209).

**S14 System states**
- [ ] The 404 page links home and to your trips.
- [ ] The "too many plans" and "too many searches" messages are announced.
- [ ] An expired session lands on log in with the reason shown.

## Results

| Release | Automated | Keyboard pass | By | Notes |
| --- | --- | --- | --- | --- |
| T-406 (2026-12-24) | Pass: 22 axe and keyboard tests, 23 contrast checks | Not yet run in a browser | — | Run before the first deploy (T-409). |
