import type * as React from "react"
import { RadioGroup as RadioGroupPrimitive } from "radix-ui"

import { cn } from "@/lib/utils"

/** Group of large, card-style radio options, e.g. trip pace: Relaxed / Balanced / Packed. */
function RadioCardGroup({
  className,
  ...props
}: React.ComponentProps<typeof RadioGroupPrimitive.Root>) {
  return (
    <RadioGroupPrimitive.Root
      data-slot="radio-card-group"
      className={cn("grid gap-3 sm:grid-cols-3", className)}
      {...props}
    />
  )
}

function RadioCard({
  className,
  title,
  description,
  ...props
}: Omit<React.ComponentProps<typeof RadioGroupPrimitive.Item>, "title"> & {
  title: string
  description?: string
}) {
  return (
    <RadioGroupPrimitive.Item
      data-slot="radio-card"
      className={cn(
        "group flex flex-col items-start gap-1 rounded-card border border-line bg-surface p-4 text-left shadow-sm transition-colors duration-(--duration-micro) ease-soft outline-none hover:bg-paper focus-visible:ring-[3px] focus-visible:ring-ring",
        "hover:border-brand-600/40 data-[state=checked]:border-brand-600 data-[state=checked]:bg-brand-50 data-[state=checked]:ring-1 data-[state=checked]:ring-brand-600",
        className
      )}
      {...props}
    >
      <span className="flex w-full items-center justify-between gap-3">
        <span className="text-h3 text-ink-900">{title}</span>
        {/* Ring + dot: selection is shown by shape, not only colour. */}
        <span
          aria-hidden="true"
          className="flex size-4 items-center justify-center rounded-full border border-ink-600 group-data-[state=checked]:border-brand-600"
        >
          <span className="hidden size-2 rounded-full bg-brand-600 group-data-[state=checked]:block" />
        </span>
      </span>
      {description && <span className="text-small text-ink-600">{description}</span>}
    </RadioGroupPrimitive.Item>
  )
}

export { RadioCardGroup, RadioCard }
