import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/**
 * tailwind-merge must know our custom token names (src/index.css), otherwise it
 * guesses: e.g. it reads `text-body` as a colour and drops `text-primary-foreground`.
 */
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["display", "display-sm", "h1", "h2", "h3", "body", "small", "caption"],
      radius: ["input", "card", "sheet"],
      ease: ["soft"],
    },
  },
});

/** Join class names; later Tailwind classes win over earlier conflicting ones. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
