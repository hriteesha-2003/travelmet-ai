import { Plane } from "lucide-react";

import { cn } from "@/lib/utils";

/** The brand mark (ADR 0071): a gradient tile with a plane, and the name. */
export function Logo({ className, inverted = false }: { className?: string; inverted?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <span
        aria-hidden="true"
        className="flex size-9 items-center justify-center rounded-xl bg-brand-gradient text-white shadow-glow"
      >
        <Plane className="size-5 -rotate-45" />
      </span>
      <span className={cn("text-h3 font-bold tracking-tight", inverted ? "text-white" : "text-ink-900")}>
        Travelmet <span className={inverted ? "text-white" : "text-brand-600"}>AI</span>
      </span>
    </span>
  );
}
