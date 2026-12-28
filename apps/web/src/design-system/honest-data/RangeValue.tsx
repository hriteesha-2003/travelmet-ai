import type { Money } from "@/lib/api/generated";
import { money } from "@/lib/format";
import { cn } from "@/lib/utils";

const SIZE = {
  inline: "",
  h3: "text-h3",
  display: "font-display text-display-sm",
} as const;

/**
 * A range value (§14): the typical amount in tabular figures, with low–high in
 * smaller secondary text, or the typical amount alone when there is no range.
 * Each amount carries `data-minor`, the minor units the API sent, so tests can
 * check the page shows the backend's numbers (T-129).
 */
export function RangeValue({
  value,
  size = "inline",
  stacked = false,
  className,
}: {
  value: Pick<Money, "low_minor" | "typical_minor" | "high_minor" | "currency">;
  size?: keyof typeof SIZE;
  /** The range on its own line, under a large total. */
  stacked?: boolean;
  className?: string;
}) {
  const { currency } = value;
  const ranged = value.low_minor !== value.high_minor;
  return (
    <span
      className={cn(
        "inline-flex gap-x-2",
        stacked ? "flex-col gap-y-0.5" : "flex-wrap items-baseline gap-y-1",
        className,
      )}
    >
      <span className={cn("tabular text-ink-900", SIZE[size])} data-minor={value.typical_minor}>
        {money(value.typical_minor, currency)}
      </span>
      {ranged && (
        <span className="tabular text-caption text-ink-600">
          <span className="sr-only">range </span>
          <span data-minor={value.low_minor}>{money(value.low_minor, currency)}</span>
          <span aria-hidden="true">–</span>
          <span className="sr-only"> to </span>
          <span data-minor={value.high_minor}>{money(value.high_minor, currency)}</span>
        </span>
      )}
    </span>
  );
}
