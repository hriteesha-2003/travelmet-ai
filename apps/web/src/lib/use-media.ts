import { useSyncExternalStore } from "react";

/** Whether a media query matches, kept up to date as it changes (T-305; shared in T-405). */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", onChange);
      return () => media.removeEventListener("change", onChange);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

/** The OS setting for reduced motion (NFR-007, §14). */
export const STILL = "(prefers-reduced-motion: reduce)";

/** True when the traveller's OS asks for reduced motion: then nothing animates (T-405). */
export function useStill(): boolean {
  return useMedia(STILL);
}
