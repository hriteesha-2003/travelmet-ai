import { animate } from "motion/mini";
import { useLayoutEffect, useRef, type ReactNode } from "react";

import { useStill } from "@/lib/use-media";

import { canAnimate, PAGE } from "./tokens";

/**
 * A block that fades and rises into place the first time it scrolls into view (ADR 0071,
 * which adds this to §14's motion map). Like the page's own rise it uses Motion's small
 * build, and it leaves no style behind.
 *
 * Nothing is ever hidden that can't be shown again: without the Web Animations API or
 * IntersectionObserver, or under the OS setting for reduced motion, the block is simply
 * there.
 */
export function Reveal({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode;
  /** Seconds, to stagger a row of cards. */
  delay?: number;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const still = useStill();

  // Before paint, so a block below the fold never shows and then vanishes.
  useLayoutEffect(() => {
    const block = ref.current;
    if (!block || still || !canAnimate() || typeof IntersectionObserver !== "function") return;
    const clear = () => {
      block.style.removeProperty("opacity");
      block.style.removeProperty("transform");
    };
    block.style.opacity = "0";
    let rise: ReturnType<typeof animate> | undefined;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        rise = animate(
          block,
          { opacity: [0, 1], transform: ["translateY(18px)", "translateY(0px)"] },
          { ...PAGE, delay },
        );
        void rise.then(clear, clear);
      },
      { rootMargin: "0px 0px -8% 0px" },
    );
    observer.observe(block);
    return () => {
      observer.disconnect();
      rise?.stop();
      clear();
    };
  }, [still, delay]);

  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  );
}
