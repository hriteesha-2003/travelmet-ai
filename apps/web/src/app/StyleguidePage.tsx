import { Bell, Heart, MoreHorizontal, Plus, Settings, Trash2 } from "lucide-react"
import { useState, type ReactNode } from "react"
import type { DateRange } from "react-day-picker"
import { Link } from "react-router"

import { CompletenessNote } from "@/design-system/honest-data/CompletenessNote"
import { CoverageBanner } from "@/design-system/honest-data/CoverageBanner"
import { ISSUE_EXAMPLES, RANGE_EXAMPLES, SOURCE_EXAMPLES } from "@/design-system/honest-data/examples"
import { IssueCallout } from "@/design-system/honest-data/IssueCallout"
import { RangeValue } from "@/design-system/honest-data/RangeValue"
import { SourceBadge, UnavailableValue } from "@/design-system/honest-data/SourceBadge"
import { Avatar, AvatarFallback } from "@/design-system/primitives/avatar"
import { Badge } from "@/design-system/primitives/badge"
import { Button, IconButton } from "@/design-system/primitives/button"
import { Checkbox } from "@/design-system/primitives/checkbox"
import { Chip, ToggleChip } from "@/design-system/primitives/chip"
import { Combobox } from "@/design-system/primitives/combobox"
import { DateRangePicker } from "@/design-system/primitives/date-range-picker"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/design-system/primitives/dialog"
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@/design-system/primitives/drawer"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/design-system/primitives/dropdown-menu"
import { Input } from "@/design-system/primitives/input"
import { Label } from "@/design-system/primitives/label"
import { RadioCard, RadioCardGroup } from "@/design-system/primitives/radio-card"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/design-system/primitives/select"
import { Skeleton } from "@/design-system/primitives/skeleton"
import { Slider } from "@/design-system/primitives/slider"
import { EmptyState, ErrorState } from "@/design-system/primitives/states"
import { Stepper } from "@/design-system/primitives/stepper"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/design-system/primitives/tabs"
import { Textarea } from "@/design-system/primitives/textarea"
import { toast } from "@/design-system/primitives/toast"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/design-system/primitives/tooltip"

const COLOURS: { token: string; hex: string; use: string; dark?: boolean }[] = [
  { token: "paper", hex: "#F7F3EC", use: "App background" },
  { token: "surface", hex: "#FFFFFF", use: "Cards, panels" },
  { token: "ink-900", hex: "#14213D", use: "Headings, primary text", dark: true },
  { token: "ink-600", hex: "#4A5568", use: "Body secondary", dark: true },
  { token: "line", hex: "#E6DFD3", use: "Borders, dividers" },
  { token: "brand-600", hex: "#0F766E", use: "Primary actions, links, focus", dark: true },
  { token: "brand-50", hex: "#E6F4F2", use: "Selected states" },
  { token: "coral-500", hex: "#E76F51", use: "Accent, over budget", dark: true },
  { token: "coral-700", hex: "#B23A1E", use: "Danger text and buttons (added)", dark: true },
  { token: "tint-200", hex: "#EADBC8", use: "Tags, editorial blocks" },
  { token: "sky-500", hex: "#4C8BF5", use: "Info, weather", dark: true },
  { token: "moss-600", hex: "#5B7F4A", use: "Success, verified", dark: true },
  { token: "amber-500", hex: "#D69E2E", use: "Warning, estimated" },
]

const DAY_COLOURS = ["day-1", "day-2", "day-3", "day-4", "day-5", "day-6", "day-7"]

const CITIES = [
  { value: "kolkata", label: "Kolkata" },
  { value: "jaipur", label: "Jaipur" },
  { value: "singapore", label: "Singapore" },
]

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="rounded-card border border-line bg-surface p-6 shadow-sm">
      <h3 id={id} className="mb-4 text-h3 text-ink-900">
        {title}
      </h3>
      <div className="flex flex-wrap items-center gap-3">{children}</div>
    </section>
  )
}

function slug(name: string): string {
  return `primitive-${name.toLowerCase().replace(/[^a-z]+/g, "-")}`
}

export function StyleguidePage() {
  const [travellers, setTravellers] = useState(2)
  const [budget, setBudget] = useState([60])
  const [city, setCity] = useState<string | null>(null)
  const [dates, setDates] = useState<DateRange | undefined>()
  const [loading, setLoading] = useState(false)

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-10 px-6 py-10">
      <header className="flex flex-col gap-2">
        <Link to="/" className="text-small text-brand-600 hover:underline">
          ← Home
        </Link>
        <h1 className="font-display text-display-sm text-ink-900 md:text-display">Styleguide</h1>
        <p className="text-ink-600">
          Travelmet design tokens and primitives (blueprint §14), light theme.
        </p>
      </header>

      {/* ---------------------------------------------------------------- Tokens */}
      <section aria-labelledby="tokens" className="flex flex-col gap-6">
        <h2 id="tokens" className="text-h1 text-ink-900">
          Tokens
        </h2>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {COLOURS.map((c) => (
            <div key={c.token} className="overflow-hidden rounded-card border border-line bg-surface">
              <div className="h-16" style={{ backgroundColor: `var(--color-${c.token})` }} />
              <div className="p-3">
                <p className="text-small font-semibold text-ink-900">{c.token}</p>
                <p className="tabular text-caption text-ink-600">{c.hex}</p>
                <p className="text-caption text-ink-600">{c.use}</p>
              </div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-small text-ink-600">Day palette:</span>
          {DAY_COLOURS.map((d, i) => (
            <span
              key={d}
              className="tabular flex size-8 items-center justify-center rounded-full text-caption font-semibold text-ink-900 ring-1 ring-ink-900/20"
              style={{ backgroundColor: `var(--color-${d})` }}
            >
              {i + 1}
            </span>
          ))}
        </div>

        <div className="flex flex-col gap-3 rounded-card border border-line bg-surface p-6">
          <p className="font-display text-display-sm text-ink-900 md:text-display">Jaipur in winter</p>
          <p className="text-h1 text-ink-900">H1 · 32/40 semibold</p>
          <p className="text-h2 text-ink-900">H2 · 24/32 semibold</p>
          <p className="text-h3 text-ink-900">H3 · 18/26 semibold</p>
          <p className="text-body text-ink-900">Body · 16/24. A hilltop fort that fits your interest in history.</p>
          <p className="text-small text-ink-600">Small · 14/20 secondary text</p>
          <p className="text-caption uppercase text-ink-600">Caption · 12/16 +2% tracking</p>
          <p className="tabular text-body text-ink-900">Tabular: ₹1,250 · 09:30 · 12.4 km</p>
        </div>

        <div className="flex flex-wrap items-end gap-6">
          {[
            ["rounded-input", "6 · inputs, chips"],
            ["rounded-card", "12 · cards"],
            ["rounded-sheet", "20 · sheets, modals"],
            ["rounded-full", "full · pills"],
          ].map(([cls, label]) => (
            <div key={cls} className="flex flex-col items-center gap-2">
              <div className={`size-16 border border-line bg-brand-50 ${cls}`} />
              <span className="text-caption text-ink-600">{label}</span>
            </div>
          ))}
          {["shadow-sm", "shadow-md", "shadow-lg"].map((cls) => (
            <div key={cls} className="flex flex-col items-center gap-2">
              <div className={`size-16 rounded-card bg-surface ${cls}`} />
              <span className="text-caption text-ink-600">{cls}</span>
            </div>
          ))}
        </div>
      </section>

      {/* ------------------------------------------------------------ Primitives */}
      <section aria-labelledby="primitives" className="flex flex-col gap-4">
        <h2 id="primitives" className="text-h1 text-ink-900">
          Primitives
        </h2>

        <div className="grid gap-4 lg:grid-cols-2">
          <Section id={slug("Button")} title="Button">
            <Button>Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger">Danger</Button>
            <Button size="sm">Small</Button>
            <Button size="lg">Large</Button>
            <Button
              loading={loading}
              onClick={() => {
                setLoading(true)
                setTimeout(() => setLoading(false), 1500)
              }}
            >
              {loading ? "Saving…" : "Click for loading"}
            </Button>
            <Button disabled>Disabled</Button>
          </Section>

          <Section id={slug("IconButton")} title="IconButton">
            <IconButton label="Add">
              <Plus />
            </IconButton>
            <IconButton label="Settings" variant="secondary">
              <Settings />
            </IconButton>
            <IconButton label="Save to favourites" variant="primary">
              <Heart />
            </IconButton>
            <IconButton label="Delete" variant="danger">
              <Trash2 />
            </IconButton>
          </Section>

          <Section id={slug("Input")} title="Input">
            <div className="flex w-full max-w-xs flex-col gap-1.5">
              <Label htmlFor="sg-name">Trip name</Label>
              <Input id="sg-name" placeholder="Winter in Jaipur" />
            </div>
            <div className="flex w-full max-w-xs flex-col gap-1.5">
              <Label htmlFor="sg-invalid">Budget</Label>
              <Input id="sg-invalid" aria-invalid defaultValue="-50" />
            </div>
          </Section>

          <Section id={slug("Textarea")} title="Textarea">
            <div className="flex w-full flex-col gap-1.5">
              <Label htmlFor="sg-notes">Notes for the planner</Label>
              <Textarea id="sg-notes" placeholder="We like quiet mornings…" />
            </div>
          </Section>

          <Section id={slug("Select")} title="Select">
            <Select>
              <SelectTrigger className="w-48" aria-label="Travel style">
                <SelectValue placeholder="Travel style" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="cultural">Cultural</SelectItem>
                <SelectItem value="foodie">Foodie</SelectItem>
                <SelectItem value="outdoors">Outdoors</SelectItem>
              </SelectContent>
            </Select>
          </Section>

          <Section id={slug("Combobox")} title="Combobox">
            <Combobox
              aria-label="Destination"
              options={CITIES}
              value={city}
              onChange={setCity}
              placeholder="Where to?"
              searchPlaceholder="Search cities…"
            />
          </Section>

          <Section id={slug("DateRangePicker")} title="DateRangePicker">
            <DateRangePicker value={dates} onChange={setDates} fromDate={new Date()} />
          </Section>

          <Section id={slug("Stepper")} title="Stepper">
            <Stepper label="Travellers" value={travellers} onChange={setTravellers} min={1} max={12} />
          </Section>

          <Section id={slug("Slider")} title="Slider">
            <div className="flex w-full max-w-xs flex-col gap-2">
              <Label>
                Daily budget <span className="tabular text-ink-600">₹{budget[0]! * 50}</span>
              </Label>
              <Slider value={budget} onValueChange={setBudget} max={100} step={1} aria-label="Daily budget" />
            </div>
          </Section>

          <Section id={slug("Chip / ToggleChip")} title="Chip / ToggleChip">
            <Chip>History</Chip>
            <Chip>Food</Chip>
            <ToggleChip defaultPressed>Museums</ToggleChip>
            <ToggleChip>Markets</ToggleChip>
            <ToggleChip>Nature</ToggleChip>
          </Section>

          <Section id={slug("Checkbox")} title="Checkbox">
            <div className="flex items-center gap-2">
              <Checkbox id="sg-check-1" defaultChecked />
              <Label htmlFor="sg-check-1">Include meals</Label>
            </div>
            <div className="flex items-center gap-2">
              <Checkbox id="sg-check-2" />
              <Label htmlFor="sg-check-2">Avoid long walks</Label>
            </div>
          </Section>

          <Section id={slug("Radio card")} title="Radio card">
            <RadioCardGroup defaultValue="balanced" aria-label="Pace" className="w-full">
              <RadioCard value="relaxed" title="Relaxed" description="2–3 stops a day" />
              <RadioCard value="balanced" title="Balanced" description="3–4 stops a day" />
              <RadioCard value="packed" title="Packed" description="5+ stops a day" />
            </RadioCardGroup>
          </Section>

          <Section id={slug("Badge")} title="Badge">
            <Badge>Default</Badge>
            <Badge variant="info">Forecast</Badge>
            <Badge variant="success">Verified</Badge>
            <Badge variant="warning">Estimated</Badge>
            <Badge variant="danger">Over budget</Badge>
            <Badge variant="sand">Editorial</Badge>
            <Badge variant="outline">Outline</Badge>
          </Section>

          <Section id={slug("Tooltip")} title="Tooltip">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button variant="secondary">Hover or focus me</Button>
              </TooltipTrigger>
              <TooltipContent>Source: OpenStreetMap, reviewed Jan 2027</TooltipContent>
            </Tooltip>
          </Section>

          <Section id={slug("Avatar")} title="Avatar">
            <Avatar>
              <AvatarFallback>HP</AvatarFallback>
            </Avatar>
            <Avatar className="size-12">
              <AvatarFallback className="bg-brand-50 text-brand-600">TM</AvatarFallback>
            </Avatar>
          </Section>

          <Section id={slug("Skeleton")} title="Skeleton">
            <div className="flex w-full items-center gap-3">
              <Skeleton className="size-12 rounded-full" />
              <div className="flex flex-1 flex-col gap-2">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            </div>
          </Section>

          <Section id={slug("Toast")} title="Toast">
            <Button variant="secondary" onClick={() => toast("Trip saved")}>
              Show toast
            </Button>
            <Button
              variant="secondary"
              onClick={() => toast.success("Plan approved", { description: "Version 2 is now final." })}
            >
              Success toast
            </Button>
          </Section>

          <Section id={slug("Modal")} title="Modal">
            <Dialog>
              <DialogTrigger asChild>
                <Button variant="secondary">Open modal</Button>
              </DialogTrigger>
              <DialogContent>
                <DialogHeader>
                  <DialogTitle>Approve this plan?</DialogTitle>
                  <DialogDescription>
                    Approving marks version 2 as final. You can still create a new version later.
                  </DialogDescription>
                </DialogHeader>
                <DialogFooter>
                  <DialogClose asChild>
                    <Button variant="secondary">Cancel</Button>
                  </DialogClose>
                  <DialogClose asChild>
                    <Button>Approve</Button>
                  </DialogClose>
                </DialogFooter>
              </DialogContent>
            </Dialog>
          </Section>

          <Section id={slug("Drawer / BottomSheet")} title="Drawer / BottomSheet">
            <Drawer>
              <DrawerTrigger asChild>
                <Button variant="secondary">Open bottom sheet</Button>
              </DrawerTrigger>
              <DrawerContent>
                <DrawerHeader>
                  <DrawerTitle>Day 2 · Old city</DrawerTitle>
                  <DrawerDescription>On phones, panels like the map open as a bottom sheet.</DrawerDescription>
                </DrawerHeader>
                <DrawerFooter>
                  <DrawerClose asChild>
                    <Button variant="secondary">Close</Button>
                  </DrawerClose>
                </DrawerFooter>
              </DrawerContent>
            </Drawer>
          </Section>

          <Section id={slug("Tabs")} title="Tabs">
            <Tabs defaultValue="itinerary" className="w-full">
              <TabsList>
                <TabsTrigger value="itinerary">Itinerary</TabsTrigger>
                <TabsTrigger value="map">Map</TabsTrigger>
                <TabsTrigger value="budget">Budget</TabsTrigger>
              </TabsList>
              <TabsContent value="itinerary" className="pt-3 text-small text-ink-600">
                Day-by-day plan.
              </TabsContent>
              <TabsContent value="map" className="pt-3 text-small text-ink-600">
                Map view.
              </TabsContent>
              <TabsContent value="budget" className="pt-3 text-small text-ink-600">
                Budget breakdown.
              </TabsContent>
            </Tabs>
          </Section>

          <Section id={slug("Dropdown menu")} title="Dropdown menu">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <IconButton label="Trip actions" variant="secondary">
                  <MoreHorizontal />
                </IconButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuLabel>Trip</DropdownMenuLabel>
                <DropdownMenuItem>Rename</DropdownMenuItem>
                <DropdownMenuItem>Duplicate</DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem className="text-coral-700">Delete</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </Section>

          <Section id={slug("EmptyState")} title="EmptyState">
            <EmptyState
              className="w-full"
              title="No trips yet"
              description="Plan your first trip and it will appear here."
              action={<Button size="sm">Create a trip</Button>}
            />
          </Section>

          <Section id={slug("ErrorState")} title="ErrorState">
            <ErrorState
              className="w-full"
              title="Place data is unavailable right now"
              description="Try again in a few minutes."
              requestId="2827d6eb425f4ecb"
              action={
                <Button size="sm" variant="secondary">
                  <Bell aria-hidden="true" />
                  Try again
                </Button>
              }
            />
          </Section>
        </div>
      </section>

      {/* ------------------------------------------------------- Honest-data states */}
      <section aria-labelledby="honest-data" className="flex flex-col gap-4">
        <h2 id="honest-data" className="text-h1 text-ink-900">
          Honest-data states
        </h2>
        <p className="text-ink-600">
          Blueprint §14: every value shows where it came from, or that it is unavailable.
        </p>
        <div className="grid gap-4 md:grid-cols-2">
          <Section id="honest-sourcebadge" title="SourceBadge">
            {Object.entries(SOURCE_EXAMPLES).map(([kind, source]) => (
              <SourceBadge key={kind} source={source} />
            ))}
          </Section>

          <Section id="honest-unavailable-value" title="Unavailable value">
            <span className="text-small">
              Entry fee <UnavailableValue source={SOURCE_EXAMPLES.unavailable} />
            </span>
            <span className="text-small">
              Without a source <UnavailableValue />
            </span>
          </Section>

          <Section id="honest-range-value" title="Range value">
            <RangeValue value={RANGE_EXAMPLES.range} size="h3" />
            <RangeValue value={RANGE_EXAMPLES.single} />
          </Section>

          <Section id="honest-completeness-note" title="Completeness note">
            <CompletenessNote count={2} />
            <CompletenessNote count={1} />
          </Section>

          <Section id="honest-coverage-banner" title="Coverage banner">
            <div className="flex w-full flex-col gap-2">
              <CoverageBanner tier="curated" />
              <CoverageBanner tier="map_only" detail="42 sights and 87 places to eat on OpenStreetMap within 5 km." />
              <CoverageBanner
                tier="insufficient"
                supported={[
                  { slug: "kolkata", name: "Kolkata", country: "India" },
                  { slug: "jaipur", name: "Jaipur", country: "India" },
                  { slug: "singapore", name: "Singapore", country: "Singapore" },
                ]}
              />
              <CoverageBanner tier="unchecked" />
            </div>
          </Section>

          <Section id="honest-issue-callout" title="Issue callout">
            <div className="flex w-full flex-col gap-2">
              {Object.entries(ISSUE_EXAMPLES).map(([severity, issue]) => (
                <IssueCallout key={severity} issue={issue} />
              ))}
            </div>
          </Section>
        </div>
      </section>
    </div>
  )
}
