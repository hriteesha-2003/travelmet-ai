// Runs before every test file (like Jest's setupFilesAfterEnv).
import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { MotionGlobalConfig } from "motion/react";
import { afterEach } from "vitest";

// findBy* and waitFor give up after 1 s by default. A role query over a whole trip page
// takes longer than that when the full suite runs at once (it failed that way twice), and
// a CI runner is slower still. Waiting ends as soon as the element is there.
configure({ asyncUtilTimeout: 4000 });

// Motion's animations finish at once in tests, so no test waits on one or sees a page
// half faded in (T-405). The motion tests turn this off where they look at the start.
MotionGlobalConfig.skipAnimations = true;

afterEach(() => {
  cleanup();
});

// jsdom does not implement these browser APIs; Radix (slider, popovers) and vaul
// (drawer) call them. Minimal stand-ins are enough for rendering tests.
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;

// Guarded: tests marked `@vitest-environment node` have no window.
if (typeof window !== "undefined") window.matchMedia ??= (query: string) =>
  ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }) as MediaQueryList;

// cmdk (the combobox list) scrolls the active option into view; jsdom has no layout.
if (typeof Element !== "undefined") Element.prototype.scrollIntoView ??= function () {};

// Leaflet decides at import whether it can draw SVG by looking for createSVGRect,
// which jsdom lacks; without it, route lines have no renderer at all.
if (typeof SVGSVGElement !== "undefined") SVGSVGElement.prototype.createSVGRect ??= function () {
  return { x: 0, y: 0, width: 0, height: 0 } as DOMRect;
};
