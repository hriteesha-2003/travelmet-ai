# ADR 0071: The vibrant-gradient look

- Status: accepted
- Date: 2026-12-27
- Changes: blueprint §14 (palette, display font, radius, shadows, motion map)
- Related: NFR-007, AC-16, AC-26; tasks T-006, T-405, T-406

## Context

On 2026-12-27 the owner reviewed the running app and found the §14 look, "editorial
travel journal" with warm paper tones and a serif display face, not modern, colourful
or eye-catching enough. Of four directions offered, they chose "vibrant gradient".

## Decision

- **Palette** (`apps/web/src/index.css`): a cool lavender-white background
  (`paper` #f6f5fd) with soft colour washes, an indigo-violet brand colour
  (`brand-600` #5b3fe0, renamed from `teal-600`; `brand-50` from `teal-50`; `tint-200`
  from `sand-200`), a rose-coral accent and brighter status colours. The day palette
  stays Okabe–Ito.
- **Gradients and glass**: `bg-brand-gradient` (indigo → violet → fuchsia) on primary
  buttons, logo and icon tiles; `bg-hero-gradient` over the landing photo (90%), on the
  sign-in panel, the dashboard band and the closing call; `glass` for sticky headers.
  Every gradient stop that carries white text is 5:1 or more.
- **Type**: the display face is heavy, tight Inter (800, −3.5%); Fraunces is no longer
  imported.
- **Shape**: radius 10 / 18 / 28; pill buttons; shadows tinted with the brand colour, and
  `shadow-glow` on primary actions. §14's "no coloured shadows" no longer holds.
- **Motion**: §14's five places, plus a sixth: `Reveal`, a block fading and rising the
  first time it scrolls into view, on Motion's small build, nothing under reduced
  motion and nothing hidden where the browser can't animate. Cards lift on hover (CSS).
- **Pages**: landing (eyebrow, gradient headline, step and feature tiles, live city
  cards, closing call), sign-in, dashboard, trip title band, planning stages as stops
  on a drawn route, frosted page headers.

## Consequences

- WCAG AA still holds: `tokens.test.ts` checks every text pair against the new values.
- The honest-data states (§14) are unchanged in meaning: SourceBadge, estimates and
  unavailable values look newer, not different.
- Snapshot tests changed with the class names only.
