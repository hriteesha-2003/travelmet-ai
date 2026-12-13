import { format } from "date-fns"
import { CalendarDays } from "lucide-react"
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
  className?: string
}

function formatRange(range: DateRange | undefined): string | null {
  if (!range?.from) return null
  if (!range.to) return format(range.from, "d MMM yyyy")
  return `${format(range.from, "d MMM")} – ${format(range.to, "d MMM yyyy")}`
}

/** Trip dates: pick a start and end day. Two months side by side on wider screens. */
function DateRangePicker({
  value,
  onChange,
  placeholder = "Pick dates",
  fromDate,
  className,
}: DateRangePickerProps) {
  const label = formatRange(value)

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="secondary" className={cn("w-64 justify-start font-normal", className)}>
          <CalendarDays aria-hidden="true" className="text-ink-600" />
          <span className={cn("tabular", !label && "text-ink-600")}>{label ?? placeholder}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <Calendar
          mode="range"
          selected={value}
          onSelect={onChange}
          numberOfMonths={2}
          disabled={fromDate ? { before: fromDate } : undefined}
          defaultMonth={value?.from ?? fromDate}
        />
      </PopoverContent>
    </Popover>
  )
}

export { DateRangePicker }
