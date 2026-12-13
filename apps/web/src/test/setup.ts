// Runs before every test file (like Jest's setupFilesAfterEnv).
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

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
