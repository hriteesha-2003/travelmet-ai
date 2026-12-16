import { Check } from "lucide-react";
import { RadioGroup } from "radix-ui";

import { cn } from "@/lib/utils";

type Props<T extends string> = {
  options: readonly T[];
  labels: Record<T, string>;
  value: T | null;
  onChange: (value: T) => void;
  "aria-labelledby": string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean;
};

/**
 * Pick one, shown as chips (S5: style and transport). A radio group underneath, so
 * arrow keys move between options and screen readers announce "1 of 5, selected".
 */
export function ChoiceChips<T extends string>({ options, labels, value, onChange, ...aria }: Props<T>) {
  return (
    <RadioGroup.Root
      value={value ?? ""}
      onValueChange={(v) => onChange(v as T)}
      className="flex flex-wrap gap-2"
      {...aria}
    >
      {options.map((option) => (
        <RadioGroup.Item
          key={option}
          value={option}
          className={cn(
            "group inline-flex h-9 items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 text-small font-medium text-ink-900",
            "transition-colors duration-(--duration-micro) ease-soft outline-none hover:bg-paper focus-visible:ring-[3px] focus-visible:ring-ring/50",
            "data-[state=checked]:border-teal-600 data-[state=checked]:bg-teal-50",
          )}
        >
          {/* The tick means colour is not the only sign of the choice. */}
          <Check aria-hidden="true" className="hidden size-4 text-teal-600 group-data-[state=checked]:block" />
          {labels[option]}
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  );
}
