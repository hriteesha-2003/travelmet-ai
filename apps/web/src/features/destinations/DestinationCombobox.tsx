import { Command as CommandPrimitive } from "cmdk";
import { Loader2, MapPin, SearchIcon } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";

import { CoverageBadge } from "@/design-system/honest-data/CoverageBadge";
import { CoverageBanner } from "@/design-system/honest-data/CoverageBanner";
import { Button } from "@/design-system/primitives/button";
import { Label } from "@/design-system/primitives/label";
import { ApiError } from "@/lib/api/client";
import type { DestinationSuggestion } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { coverageCounts } from "./coverage-counts";
import { placeLabel } from "./place-label";
import {
  MIN_QUERY_LENGTH,
  normaliseQuery,
  useDestinationSearch,
} from "./useDestinationSearch";

function itemKey(place: DestinationSuggestion, index: number): string {
  return `${place.osm_id ?? `${place.lat},${place.lon}`}-${index}`;
}

type Props = {
  value: DestinationSuggestion | null;
  onChange: (place: DestinationSuggestion | null) => void;
  label?: string;
  className?: string;
  /** A field error from the form (e.g. "Choose a destination from the list."). */
  error?: string;
  /** Text to start searching with, e.g. from a "Plan a trip to Jaipur" link. */
  initialQuery?: string;
  /** True while the chosen place's map coverage is being counted (T-134). */
  checkingCoverage?: boolean;
};

/**
 * Destination autocomplete (S5, T-108). Typing is debounced; picking a result hands the
 * parent everything TRIP-03 needs (name, coordinates, time zone, coverage tier), and the
 * tier and what it means are shown right away (TRIP-08).
 */
export function DestinationCombobox({
  value,
  onChange,
  label = "Destination",
  className,
  error,
  initialQuery,
  checkingCoverage = false,
}: Props) {
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(
    value ? placeLabel(value) : (initialQuery ?? ""),
  );
  const [open, setOpen] = useState(false);
  const search = useDestinationSearch(value ? "" : text);
  const items = search.data?.items ?? [];
  const typedEnough = normaliseQuery(text).length >= MIN_QUERY_LENGTH;
  const waiting = search.settling || search.isFetching;
  const showList = open && !value && typedEnough;

  // cmdk 1.1 always marks its input expanded and pointing at its list, after our own
  // props, but the list here exists only while shown. Keep the input truthful for
  // screen readers (WCAG 4.1.2; axe aria-valid-attr-value, T-406).
  const listId = useRef<string | null>(null);
  useLayoutEffect(() => {
    const input = inputRef.current;
    if (!input) return;
    listId.current ??= input.getAttribute("aria-controls");
    input.setAttribute("aria-expanded", String(showList));
    if (showList && listId.current) input.setAttribute("aria-controls", listId.current);
    else input.removeAttribute("aria-controls");
  });

  function pick(place: DestinationSuggestion) {
    onChange(place);
    setText(placeLabel(place));
    setOpen(false);
  }

  function edit(next: string) {
    setText(next);
    setOpen(true);
    if (value) onChange(null); // typing again means choosing again
  }

  // The API's own words when it says why: an outage, or too many searches (§16.3, T-404).
  const errorMessage =
    search.error instanceof ApiError &&
    (search.error.code === "geocoding_unavailable" ||
      search.error.code === "rate_limited")
      ? search.error.message
      : "Search isn't working right now. Please try again.";

  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      {/* cmdk names the input with its own hidden label and sets its own id, so this
          visible copy is for sight only: clicking it focuses the input. */}
      <Label aria-hidden="true" onClick={() => inputRef.current?.focus()}>
        {label}
      </Label>
      <CommandPrimitive
        shouldFilter={false}
        label={label}
        className="relative"
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
        }}
      >
        <div className="relative">
          <SearchIcon
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-600"
          />
          <CommandPrimitive.Input
            ref={inputRef}
            value={text}
            onValueChange={edit}
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            // A suggested place opens its results straight away.
            autoFocus={Boolean(initialQuery) && !value}
            placeholder="Search a city, e.g. Jaipur"
            autoComplete="off"
            aria-invalid={error ? true : undefined}
            aria-describedby={
              [error && `${id}-error`, value && `${id}-coverage`]
                .filter(Boolean)
                .join(" ") || undefined
            }
            className={cn(
              "h-11 w-full rounded-md border border-input bg-transparent pr-10 pl-9 text-base shadow-xs outline-none md:text-sm",
              "aria-invalid:border-destructive",
              "placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50",
            )}
          />
          {showList && waiting && (
            <Loader2
              aria-hidden="true"
              className="absolute top-1/2 right-3 size-4 -translate-y-1/2 animate-spin text-ink-600"
            />
          )}
        </div>

        {showList && (
          <CommandPrimitive.List
            // Keep focus in the input so a click selects instead of closing the list.
            onMouseDown={(e) => e.preventDefault()}
            className="absolute top-full z-20 mt-1 max-h-80 w-full overflow-y-auto rounded-md border border-line bg-surface p-1 shadow-lg"
          >
            {search.isError ? (
              <div
                role="alert"
                className="flex items-center justify-between gap-3 px-2 py-3 text-sm"
              >
                <span className="text-ink-900">{errorMessage}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => search.refetch()}
                >
                  Try again
                </Button>
              </div>
            ) : items.length === 0 ? (
              <p role="status" className="px-2 py-3 text-sm text-ink-600">
                {waiting
                  ? "Searching…"
                  : `No places match “${normaliseQuery(text)}”.`}
              </p>
            ) : (
              items.map((place, index) => (
                <CommandPrimitive.Item
                  key={itemKey(place, index)}
                  value={itemKey(place, index)}
                  onSelect={() => pick(place)}
                  className="flex cursor-pointer items-start gap-2 rounded-sm px-2 py-2 text-sm data-[selected=true]:bg-tint-200"
                >
                  <MapPin
                    aria-hidden="true"
                    className="mt-0.5 size-4 shrink-0 text-brand-600"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium text-ink-900">
                      {place.name}
                    </span>
                    <span className="block truncate text-ink-600">
                      {[place.region, place.country]
                        .filter(Boolean)
                        .join(", ") || "Location details unavailable"}
                    </span>
                  </span>
                  <CoverageBadge tier={place.coverage.tier} />
                </CommandPrimitive.Item>
              ))
            )}
            <p className="border-t border-line px-2 pt-2 pb-1 text-xs text-ink-600">
              Search by Photon · © OpenStreetMap contributors
            </p>
          </CommandPrimitive.List>
        )}
      </CommandPrimitive>

      {error && (
        <p id={`${id}-error`} className="text-small text-coral-700">
          {error}
        </p>
      )}
      {value && (
        <div id={`${id}-coverage`} aria-live="polite" className="text-sm text-ink-600">
          {checkingCoverage ? (
            <span>Checking map coverage…</span>
          ) : (
            // §14: the coverage banner, shown when a trip is created.
            <CoverageBanner
              tier={value.coverage.tier}
              detail={coverageCounts(value.coverage)}
              webPrices={value.coverage.web_prices}
            />
          )}
        </div>
      )}
    </div>
  );
}
