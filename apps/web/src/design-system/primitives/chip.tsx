import type * as React from "react"
import { Check } from "lucide-react"
import { Toggle } from "radix-ui"

import { cn } from "@/lib/utils"

const chipBase =
  "inline-flex h-9 items-center gap-1.5 rounded-full border px-3.5 text-small font-medium transition-colors duration-(--duration-micro) ease-soft"

/** Static label chip, e.g. an interest tag. */
function Chip({ className, ...props }: React.ComponentProps<"span">) {
  return (
    <span
      data-slot="chip"
      className={cn(chipBase, "border-transparent bg-tint-200 text-ink-900", className)}
      {...props}
    />
  )
}

/**
 * Selectable chip, e.g. interests on the trip form. Announced as a toggle button
 * (aria-pressed); the check mark means colour is not the only signal of selection.
 */
function ToggleChip({
  className,
  children,
  ...props
}: React.ComponentProps<typeof Toggle.Root>) {
  return (
    <Toggle.Root
      data-slot="toggle-chip"
      className={cn(
        chipBase,
        "group border-line bg-surface text-ink-900 outline-none hover:bg-paper focus-visible:ring-[3px] focus-visible:ring-ring",
        "hover:border-brand-600/40 data-[state=on]:border-transparent data-[state=on]:bg-brand-600 data-[state=on]:bg-brand-gradient data-[state=on]:text-white data-[state=on]:shadow-md",
        className
      )}
      {...props}
    >
      <Check aria-hidden="true" className="hidden size-4 text-white group-data-[state=on]:block" />
      {children}
    </Toggle.Root>
  )
}

export { Chip, ToggleChip }
