import { Ban, Calculator, CalendarRange, CircleCheck, CircleDashed, CloudSun, Sparkles, UserRound } from "lucide-react";
import type { ReactNode } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/design-system/primitives/tooltip";
import type { SourceRef } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { sourceDetails, sourceLabel, type SourceKind } from "./source";

const STYLE: Record<SourceKind, { icon: ReactNode; className: string }> = {
  sourced: { icon: <CircleCheck />, className: "border-moss-600/40 bg-moss-600/10" },
  estimate: { icon: <CircleDashed />, className: "border-amber-500/50 bg-amber-500/15" },
  forecast: { icon: <CloudSun />, className: "border-sky-500/40 bg-sky-500/10" },
  typical: { icon: <CalendarRange />, className: "border-sky-500/40 bg-sky-500/10" },
  calculated: { icon: <Calculator />, className: "border-line bg-sand-200" },
  user: { icon: <UserRound />, className: "border-line bg-sand-200" },
  ai: { icon: <Sparkles />, className: "border-line bg-surface" },
  unavailable: { icon: <Ban />, className: "border-line bg-surface text-ink-600" },
};

/**
 * Where a value came from (§14, ITIN-11): a small text badge with an icon, so
 * colour is never the only signal. Focus or hover shows the full SourceRef.
 */
export function SourceBadge({ source }: { source: SourceRef }) {
  const label = sourceLabel(source);
  const style = STYLE[label.kind];
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`Source: ${label.text}`}
          data-source={label.kind}
          className={cn(
            "inline-flex h-5 shrink-0 items-center gap-1 rounded-full border px-1.5 text-caption text-ink-900 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 [&_svg]:size-3",
            style.className,
          )}
        >
          <span aria-hidden="true">{style.icon}</span>
          {label.text}
        </button>
      </TooltipTrigger>
      <TooltipContent>
        {sourceDetails(source).map((line) => (
          <p key={line}>{line}</p>
        ))}
      </TooltipContent>
    </Tooltip>
  );
}

/** A badge's look without its tooltip, for legends: what each kind of label means. */
export function SourcePill({ kind, text }: { kind: SourceKind; text: string }) {
  const style = STYLE[kind];
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-1 rounded-full border px-1.5 text-caption text-ink-900 [&_svg]:size-3",
        style.className,
      )}
    >
      <span aria-hidden="true">{style.icon}</span>
      {text}
    </span>
  );
}

/** A missing value: a dash and "Unavailable", never a zero (§14). Its reason is in
 * the source badge beside it, shown on hover, focus or tap. */
export function Unavailable() {
  return (
    <span className="text-ink-600">
      <span aria-hidden="true">— </span>Unavailable
    </span>
  );
}

/** A `{value, source}` field: the value (or Unavailable) followed by its source. */
export function FactValue<T>({
  fact,
  children,
  className,
}: {
  fact: { value: T | null; source: SourceRef };
  children: (value: T) => ReactNode;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-x-1.5 gap-y-1", className)}>
      {fact.value === null ? <Unavailable /> : children(fact.value)}
      <SourceBadge source={fact.source} />
    </span>
  );
}
