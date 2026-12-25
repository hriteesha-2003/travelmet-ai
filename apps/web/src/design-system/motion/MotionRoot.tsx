import { animate } from "motion/mini";
import { LazyMotion, MotionConfig } from "motion/react";
import { useLayoutEffect } from "react";
import { Outlet, useLocation } from "react-router";

import { useStill } from "@/lib/use-media";

import { canAnimate, PAGE } from "./tokens";

const features = () => import("./features").then((module) => module.default);

/**
 * Motion for every page (T-405, §14's motion map): the library in five places only.
 * This is the first, a page fading and rising into place as it opens. The others are
 * onboarding's step slide, a planning stage completing, stops moving when the plan
 * changes, and a stop's card answering its map pin.
 *
 * Under the OS setting for reduced motion nothing animates: each place checks
 * `useStill`, and MotionConfig turns off anything Motion would move by itself.
 *
 * The page and the map pin use Motion's small build (`motion/mini`), which hands the
 * animation to the browser. The full engine stays in the features chunk, which loads
 * after the first page, so the main bundle grows by about 10 KB gzipped, not 35.
 */
export function MotionRoot() {
  const still = useStill();
  const { pathname } = useLocation();

  // Before paint, so the page never shows for a frame and then jumps back to start.
  useLayoutEffect(() => {
    const main = document.getElementById("main");
    // Motion's small build animates through the browser (WAAPI); without it, no motion.
    if (still || !main || !canAnimate()) return;
    const rise = animate(main, { opacity: [0, 1], transform: ["translateY(8px)", "translateY(0px)"] }, PAGE);
    // Nothing is left on the page afterwards: a transform would hold fixed children.
    const clear = () => {
      main.style.removeProperty("opacity");
      main.style.removeProperty("transform");
    };
    void rise.then(clear, clear);
    return () => {
      rise.stop();
      clear();
    };
  }, [pathname, still]);

  return (
    <LazyMotion features={features} strict>
      <MotionConfig reducedMotion={still ? "always" : "never"}>
        <Outlet />
      </MotionConfig>
    </LazyMotion>
  );
}
