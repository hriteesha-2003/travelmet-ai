import { format } from "date-fns"
import { CalendarDays } from "lucide-react"
import { useSyncExternalStore } from "react"
import type { DateRange } from "react-day-picker"

import { Button } from "@/design-system/primitives/button"
import { Calendar } from "@/design-system/primitives/calendar"
import { Popover, PopoverContent, PopoverTrigger } from "@/design-system/primitives/popover"
import { cn } from "@/lib/utils"

interface DateRangePickerProps {
  value: DateRange | undefined
  onChange: (range: DateRange | undefined) => void
  placeholder?: string
  /** Earliest selectable day (e.g. today for new trips). */
  fromDate?: Date
  /** Latest selectable day. */
  toDate?: Date
  className?: string
  id?: string
  "aria-invalid"?: boolean
  "aria-describedby"?: string
}

// Two months side by side need ~560 px; narrower screens get one, so nothing is cut off.
const WIDE = "(min-width: 640px)"

function useWideScreen(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const query = window.matchMedia(WIDE)
      query.addEventListener("change", onChange)
      return () => query.removeEventListener("change", onChange)
    },
    () => window.matchMedia(WIDE).matches,
    () => true
  )
}

function formatRange(range: DateRange | undefined): string | null {
  if (!range?.from) return null
  if (!range.to) return format(range.from, "d MMM yyyy")
  return `${format(range.from, "d MMM")} – ${format(range.to, "d MMM yyyy")}`
}

/** Trip dates: pick a start and end day. Two months side by side on wider screens, one on phones. */
function DateRangePicker({
  value,
  onChange,
  placeholder = "Pick dates",
  fromDate,
  toDate,
  className,
  ...trigger
}: DateRangePickerProps) {
  const label = formatRange(value)
  const wide = useWideScreen()

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="secondary"
          className={cn(
            "w-64 justify-start font-normal aria-invalid:border-destructive",
            className
          )}
          {...trigger}
        >
          <CalendarDays aria-hidden="true" className="text-ink-600" />
          <span className={cn("tabular", !label && "text-ink-600")}>{label ?? placeholder}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <Calendar
          mode="range"
          selected={value}
          onSelect={onChange}
          numberOfMonths={wide ? 2 : 1}
          disabled={[
            ...(fromDate ? [{ before: fromDate }] : []),
            ...(toDate ? [{ after: toDate }] : []),
          ]}
          defaultMonth={value?.from ?? fromDate}
        />
      </PopoverContent>
    </Popover>
  )
}

export { DateRangePicker }
