import { format } from "date-fns"
import { CalendarDays } from "lucide-react"
import { lazy, Suspense, useSyncExternalStore } from "react"
import type { DateRange } from "react-day-picker"

import { Button } from "@/design-system/primitives/button"
import { Popover, PopoverContent, PopoverTrigger } from "@/design-system/primitives/popover"
import { cn } from "@/lib/utils"

// The calendar (react-day-picker) loads when it is first wanted, not with the page: the
// landing page's search has this picker, and most visitors never open it (T-411).
// Pointing at or focusing the button starts the download, so it is there by the click.
const loadCalendar = () => import("@/design-system/primitives/calendar")
const Calendar = lazy(() => loadCalendar().then((module) => ({ default: module.Calendar })))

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
          onPointerEnter={() => void loadCalendar()}
          onFocus={() => void loadCalendar()}
          {...trigger}
        >
          <CalendarDays aria-hidden="true" className="text-ink-600" />
          <span className={cn("tabular", !label && "text-ink-600")}>{label ?? placeholder}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <Suspense
          fallback={
            <p role="status" className="w-64 p-6 text-center text-small text-ink-600">
              Loading the calendar…
            </p>
          }
        >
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
        </Suspense>
      </PopoverContent>
    </Popover>
  )
}

export { DateRangePicker }
