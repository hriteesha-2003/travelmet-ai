import type { MouseEvent } from "react";

/**
 * The first stop for the keyboard on every page (WCAG 2.4.1, NFR-007, T-406): hidden
 * until focused, it moves focus into the page's <main id="main">, past the header.
 * Focus is moved by hand so the router never sees a "#main" navigation.
 */
export function SkipLink() {
  function skip(event: MouseEvent<HTMLAnchorElement>) {
    const main = document.getElementById("main");
    if (!main) return;
    event.preventDefault();
    main.tabIndex = -1;
    main.focus();
  }
  return (
    <a
      href="#main"
      onClick={skip}
      className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-input focus:bg-surface focus:px-4 focus:py-2 focus:text-ink-900 focus:shadow-lg"
    >
      Skip to main content
    </a>
  );
}
