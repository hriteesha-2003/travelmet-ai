import { Ban, Calculator, CalendarRange, CircleCheck, CircleDashed, CloudSun, Sparkles, UserRound } from "lucide-react";
import { useState, type ReactElement, type ReactNode } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/design-system/primitives/tooltip";
import type { SourceRef } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { useEstimateOwner } from "./owner";
import { reasonText, sourceDetails, sourceLabel, type SourceKind } from "./source";

const STYLE: Record<SourceKind, { icon: ReactNode; className: string }> = {
  sourced: { icon: <CircleCheck />, className: "border-moss-600/40 bg-moss-600/10" },
  estimate: { icon: <CircleDashed />, className: "border-amber-500/50 bg-amber-500/15" },
  forecast: { icon: <CloudSun />, className: "border-sky-500/40 bg-sky-500/10" },
  typical: { icon: <CalendarRange />, className: "border-sky-500/40 bg-sky-500/10" },
  calculated: { icon: <Calculator />, className: "border-line bg-tint-200" },
  user: { icon: <UserRound />, className: "border-line bg-tint-200" },
  ai: { icon: <Sparkles />, className: "border-line bg-surface" },
  unavailable: { icon: <Ban />, className: "border-line bg-surface text-ink-600" },
};

const PILL =
  "inline-flex h-5 shrink-0 items-center gap-1 rounded-full border px-1.5 text-caption text-ink-900 [&_svg]:size-3";

/**
 * The full SourceRef on hover, focus or tap (§14). Radix tooltips ignore taps, so a
 * click opens it too: on a phone a tap is the only way in. Escape, or a tap
 * elsewhere, closes it.
 */
function SourceTip({ source, children }: { source: SourceRef; children: ReactElement }) {
  const [open, setOpen] = useState(false);
  const owner = useEstimateOwner();
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger
        asChild
        onClick={(event) => {
          event.preventDefault(); // Radix closes the tooltip on click; a tap should open it
          setOpen(true);
        }}
      >
        {children}
      </TooltipTrigger>
      <TooltipContent>
        {sourceDetails(source, owner).map((line) => (
          <p key={line}>{line}</p>
        ))}
      </TooltipContent>
    </Tooltip>
  );
}

/**
 * Where a value came from (§14, ITIN-11): a small text badge with an icon, so
 * colour is never the only signal. Hover, focus or tap shows the full SourceRef.
 */
export function SourceBadge({ source }: { source: SourceRef }) {
  const label = sourceLabel(source, useEstimateOwner());
  const style = STYLE[label.kind];
  return (
    <SourceTip source={source}>
      <button
        type="button"
        aria-label={`Source: ${label.text}`}
        data-source={label.kind}
        className={cn(PILL, "outline-none focus-visible:ring-[3px] focus-visible:ring-ring", style.className)}
      >
        <span aria-hidden="true">{style.icon}</span>
        {label.text}
      </button>
    </SourceTip>
  );
}

/** A badge's look without its tooltip, for legends: what each kind of label means. */
export function SourcePill({ kind, text }: { kind: SourceKind; text: string }) {
  const style = STYLE[kind];
  return (
    <span className={cn(PILL, style.className)}>
      <span aria-hidden="true">{style.icon}</span>
      {text}
    </span>
  );
}

/**
 * A missing value (§14): a dash and "Unavailable" in ink-600, never a zero. With
 * its source, the reason ("No entry-fee data for this place") is in its name and
 * shows on hover, focus or tap. Without one, it is plain text.
 */
export function UnavailableValue({ source, className }: { source?: SourceRef; className?: string }) {
  const text = (
    <>
      <span aria-hidden="true">— </span>Unavailable
    </>
  );
  if (!source) return <span className={cn("text-ink-600", className)}>{text}</span>;
  return (
    <SourceTip source={source}>
      <button
        type="button"
        aria-label={`Unavailable: ${reasonText(source.reason)}`}
        data-unavailable=""
        className={cn(
          "rounded-sm text-ink-600 underline decoration-dotted underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring",
          className,
        )}
      >
        {text}
      </button>
    </SourceTip>
  );
}

/**
 * A `{value, source}` field (ITIN-11): the value followed by its source badge, or,
 * when there is none, Unavailable carrying its own reason and source.
 */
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
      {fact.value === null ? (
        <UnavailableValue source={fact.source} />
      ) : (
        <>
          {children(fact.value)}
          <SourceBadge source={fact.source} />
        </>
      )}
    </span>
  );
}
