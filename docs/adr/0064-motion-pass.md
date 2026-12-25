# ADR 0064: The motion pass

- Status: accepted
- Date: 2026-12-25
- Related: blueprint §14 (motion scale, motion map), NFR-007, AC-26; task T-405

## Context

§14's motion map names one library, Motion, for five places: a page fading and rising
as it opens, onboarding's step slide, a planning stage completing, cards moving when
the plan changes, and a card answering its map pin. Everything else stays CSS. All of
it must stop under the OS setting for reduced motion, and no animation may suggest
work that isn't happening (AC-26). T-405's check: the OS setting removes motion.

## Decision

- **Motion is added** (`motion` 15, approved for T-405). It is loaded through
  `LazyMotion` with `strict`, so only the small `m` components sit in the main bundle.
  The animation and layout features (`domMax`) load in their own chunk once the app
  has started.
- **The page and the map pin use `motion/mini`**, Motion's small build, which hands the
  animation to the browser (Web Animations API). The full `animate` would put Motion's
  whole engine in the main bundle: 35 KB gzipped against 10 KB this way. Where the
  browser has no Web Animations API, these two simply don't animate.
- **The five places.**
  - `MotionRoot`, the root route, fades and lifts `#main` by 8 px over 400 ms when the
    path changes, before paint, and then removes its styles. It animates the page's
    `<main>`, not a wrapper keyed by path, so the auth guards don't remount on every
    navigation.
  - Onboarding's question slides 24 px in from the side it came from (250 ms). The first
    question doesn't slide.
  - A planning stage's check pops in (150 ms), but only if the row was shown running
    first. So the animation follows a real event. Stages already finished when the page
    opens, as when its events are replayed, show their check still.
  - Each stop and the leg into it sits in a `layout="position"` wrapper, so a move,
    replace, remove or an edit form opening makes the stops glide rather than jump. A
    stop that arrives after the list first appears, such as a replacement, fades in.
    Dragging moves the card inside the wrapper (dnd-kit), so the two motions never act
    on the same element. A move to another day fades the stop in at its new place;
    shared `layoutId`s were left out because switching views on phones would make every
    card fly in.
  - A map pin's card gets a ring that comes and goes (1.2 s) after the scroll to it.
- **Reduced motion takes all of it away**, opacity included. Each place reads
  `useStill()` (the app's own media-query hook, not Motion's, which is cached when it
  loads and can't be tested), and `MotionConfig reducedMotion="always"` covers anything
  Motion would move by itself. Leaflet's zoom, fade and marker animations, and its
  `fitBounds`, are off too. The existing CSS rule already stops CSS transitions,
  including dnd-kit's.
- **The Create Trip bar is sticky, not fixed.** A transform on `<main>`, even for
  400 ms, would anchor a fixed child to it. The sticky bar looks and behaves the same,
  as the layout check confirms at 360 and 320 px.
- **Tests skip animations** (`MotionGlobalConfig.skipAnimations` in the setup), so no
  test sees a page half faded in. The motion tests turn it off to see first frames, and
  stand in for the Web Animations API, which jsdom lacks.

## Consequences

- The five places are the only uses of Motion. A sixth needs a reason in this ADR.
- The main bundle grows by about 10 KB gzipped. The features chunk is 44 KB gzipped,
  loaded after the first page.
- Pointer dragging is still untested in a real browser (T-406), and so is how its
  layout motion feels after a drop.
