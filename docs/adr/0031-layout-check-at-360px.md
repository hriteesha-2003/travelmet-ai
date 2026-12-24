# ADR 0031: Checking the P0 screens at 360 px in headless Chrome

- Status: accepted
- Date: 2026-12-24
- Related: blueprint NFR-012 ("layouts from 360 px wide"), §14 screens; task T-407;
  ADR 0030 (accessibility checks)

## Context

T-407's check is "No horizontal scroll at 360 px" on the P0 screens. Horizontal
scroll is a layout property. jsdom, where the unit tests run, computes no layout, so
the check needs a real browser engine.

The usual tools, Playwright or Puppeteer, are new dependencies with browser
downloads. Two things were already available:
- GitHub's Ubuntu runners come with Google Chrome.
- Node 22+ has a built-in WebSocket, which is all Chrome's DevTools protocol needs.

## Decision

1. **`apps/web/scripts/check-layout.mjs`, with no new packages** (`npm run
   check:layout`). It works like this:
   - It serves the build with `vite preview` and starts headless Chrome.
   - It opens each P0 screen with phone emulation at 360 × 780.
   - It fails if the page is wider than the viewport, naming the elements that stick
     out.
   - `--width N` checks another width. `--shots DIR` saves a full-page PNG of each
     screen for review.
2. **The API is faked inside the page.** A script replaces `fetch` before the app
   loads, with the same reply shapes as `src/test/app.tsx`. It uses the golden
   itinerary fixtures and an event stream for the planning screens, so no backend is
   needed.
   - Map tiles are blocked, so a check never sends traffic to openstreetmap.org.
3. **21 screens and states**, the same ones the axe test covers. They include:
   - the destination list open;
   - the model calls open;
   - long names: a one-word place name in a display heading, a long card title.
4. **CI runs it after the build** in the web job, at 360 px.
   - It adds `--no-sandbox` only when `CI` is set: runners restrict the namespaces
     Chrome's sandbox needs, and only local pages load.
5. **Fixes it found:**
   - A long one-word destination name widened the trip page by 31 px. Headings now use
     `overflow-wrap: anywhere`, and body text uses `break-word`.
   - At 320 px, the Itinerary / Map / Budget switch was 13 px too wide. Its buttons are
     tighter on phones. All 21 screens now fit at 320 px too, the WCAG 1.4.10 reflow
     width.
   - The model calls table sits in its own focusable, labelled scroller, with numbers
     and times kept on one line. The table may scroll; the page never does.
   - `scroll-padding-bottom` keeps focus and anchor jumps above the fixed phone bar
     (S5) and the sticky review bar (S7), for WCAG 2.4.11.

## Consequences

- A layout change that makes a P0 screen scroll sideways at 360 px fails CI. The
  failure names the element.
- Only Chrome is measured. NFR-012 also names Firefox, Safari and Edge. Edge shares
  Chrome's engine. Firefox and Safari differences, such as font metrics and
  scrollbars, are left to the manual release checklist (docs/accessibility.md).
- The data is fixed: the golden Jaipur plans plus two long names. Real trips can hold
  longer text, which the global wrapping rules are there to absorb.
- If CI's runner image stops shipping Chrome, set `CHROME_PATH` or install Chrome in
  the job.
