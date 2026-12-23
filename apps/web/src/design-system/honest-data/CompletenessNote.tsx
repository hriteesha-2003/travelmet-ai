import { cn } from "@/lib/utils";

/**
 * The completeness note (§14, BUD-07): "2 items have unknown costs", under every
 * budget total. Nothing when every item has a price.
 */
export function CompletenessNote({ count, className }: { count: number; className?: string }) {
  if (count <= 0) return null;
  return (
    <p data-completeness={count} className={cn("text-caption text-ink-600", className)}>
      {count} {count === 1 ? "item has" : "items have"} unknown costs
    </p>
  );
}
