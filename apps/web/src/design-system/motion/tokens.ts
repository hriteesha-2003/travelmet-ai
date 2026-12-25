/**
 * §14's motion scale for the Motion library (T-405): 150 ms for small things, 250 ms
 * for panels, 400 ms for a page, all on the same curve. Seconds, as Motion counts them.
 */
export const EASE = [0.2, 0.8, 0.2, 1] as const;

export const MICRO = { duration: 0.15, ease: EASE };
export const PANEL = { duration: 0.25, ease: EASE };
export const PAGE = { duration: 0.4, ease: EASE };

/** Whether this browser can run Motion's small build, which uses the Web Animations API. */
export function canAnimate(): boolean {
  return typeof Animation === "function" && typeof KeyframeEffect === "function" && "animate" in Element.prototype;
}
