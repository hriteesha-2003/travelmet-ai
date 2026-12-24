import { Minus, Plus } from "lucide-react"
import { useId } from "react"

import { IconButton } from "@/design-system/primitives/button"
import { cn } from "@/lib/utils"

interface StepperProps {
  label: string
  value: number
  onChange: (value: number) => void
  min?: number
  max?: number
  step?: number
  className?: string
}

/** Number stepper, e.g. travellers or trip days. Keyboard: type a number or use the buttons. */
function Stepper({ label, value, onChange, min = 0, max = 99, step = 1, className }: StepperProps) {
  const id = useId()
  const clamp = (n: number) => Math.min(max, Math.max(min, n))

  return (
    <div data-slot="stepper" className={cn("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-small font-medium text-ink-900">
        {label}
      </label>
      <div className="inline-flex w-fit items-center rounded-input border border-line bg-surface">
        {/* type="button": inside a form, a plain button would submit it (T-210). */}
        <IconButton
          type="button"
          label={`Decrease ${label}`}
          size="icon-sm"
          onClick={() => onChange(clamp(value - step))}
          disabled={value <= min}
        >
          <Minus />
        </IconButton>
        <input
          id={id}
          type="number"
          inputMode="numeric"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(e) => {
            const n = Number(e.target.value)
            if (!Number.isNaN(n)) onChange(clamp(n))
          }}
          className="tabular h-9 w-12 border-x border-line bg-transparent text-center text-body outline-none focus-visible:ring-[3px] focus-visible:ring-ring [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
        />
        <IconButton
          type="button"
          label={`Increase ${label}`}
          size="icon-sm"
          onClick={() => onChange(clamp(value + step))}
          disabled={value >= max}
        >
          <Plus />
        </IconButton>
      </div>
    </div>
  )
}

export { Stepper }
