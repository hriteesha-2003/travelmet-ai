import { Info, OctagonAlert, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import type { Issue } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { CHECK_LABEL } from "./issues";

const SEVERITY: Record<Issue["severity"], { word: string; icon: ReactNode; className: string }> = {
  critical: { word: "Critical", icon: <OctagonAlert />, className: "border-coral-700/50 bg-coral-500/10" },
  warning: { word: "Warning", icon: <TriangleAlert />, className: "border-amber-500/50 bg-amber-500/10" },
  info: { word: "Note", icon: <Info />, className: "border-sky-500/40 bg-sky-500/10" },
};

/**
 * An issue callout (§14, S7): what a deterministic check found. Coral for critical,
 * amber for a warning, and the severity in words too, so colour is never the only
 * signal. It names the check and the affected day.
 */
export function IssueCallout({ issue, showDay = true, className }: { issue: Issue; showDay?: boolean; className?: string }) {
  const look = SEVERITY[issue.severity];
  const where = showDay && issue.day != null ? `Day ${issue.day}` : null;
  return (
    <div
      data-severity={issue.severity}
      data-check={issue.check}
      className={cn("flex gap-3 rounded-card border p-3 text-small text-ink-900", look.className, className)}
    >
      <span aria-hidden="true" className="mt-0.5 [&_svg]:size-4">
        {look.icon}
      </span>
      <div className="flex min-w-0 flex-col gap-0.5">
        <p className="font-medium">
          {look.word}
          <span aria-hidden="true"> · </span>
          <span className="sr-only">: </span>
          {CHECK_LABEL[issue.check]}
          {where && (
            <>
              <span aria-hidden="true"> · </span>
              <span className="sr-only">, </span>
              {where}
            </>
          )}
        </p>
        <p>{issue.message}</p>
      </div>
    </div>
  );
}
