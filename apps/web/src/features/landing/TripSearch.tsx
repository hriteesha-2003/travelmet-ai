import { ArrowRight } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { DateRangePicker } from "@/design-system/primitives/date-range-picker";
import { Input } from "@/design-system/primitives/input";
import { Label } from "@/design-system/primitives/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/design-system/primitives/select";
import { Stepper } from "@/design-system/primitives/stepper";
import { EMPTY_SEARCH, createTripPath, type TripSearch as Search } from "@/features/trips/handoff";
import { CURRENCIES, type Currency, LIMITS, addMonthsIso, parseAmount, todayIn } from "@/features/trips/rules";
import { localDate, tripDays } from "@/features/trips/trip-form";
import { useMaxDays } from "@/features/trips/useTripLimits";

type Problems = { dates?: string; budget?: string };

function check(search: Search, maxDays: number): Problems {
  const problems: Problems = {};
  const days = tripDays(search.dates);
  if (days !== undefined && days > maxDays) problems.dates = `Pick ${LIMITS.minDays} to ${maxDays} days.`;
  if (search.budget.trim()) {
    const amount = parseAmount(search.budget, search.currency);
    if (amount.error) problems.budget = amount.error;
  }
  return problems;
}

/**
 * S1's compact search: where, when, who, budget (DISC-01, T-132). It hands what was
 * entered to Create Trip (S5), which finds the place and checks everything again.
 * Each field is optional: S5 asks for whatever is missing.
 */
export function TripSearch() {
  const navigate = useNavigate();
  const maxDays = useMaxDays();
  const [search, setSearch] = useState<Search>(EMPTY_SEARCH);
  const [problems, setProblems] = useState<Problems>({});
  const ids = { where: useId(), when: useId(), budget: useId() };
  // The browser's today: S5 checks the start date against the destination's own calendar.
  const today = todayIn(Intl.DateTimeFormat().resolvedOptions().timeZone, new Date());

  const set = <K extends keyof Search>(key: K, value: Search[K]) => {
    setSearch((s) => ({ ...s, [key]: value }));
    setProblems((p) => ({ ...p, [key === "currency" ? "budget" : key]: undefined }));
  };

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = check(search, maxDays);
    setProblems(found);
    if (Object.values(found).some(Boolean)) return;
    navigate(createTripPath(search));
  }

  return (
    <form
      role="search"
      aria-label="Plan a trip"
      noValidate
      onSubmit={onSubmit}
      className="grid gap-4 rounded-card bg-surface p-5 text-left shadow-md sm:grid-cols-2 lg:grid-cols-[1.4fr_1.2fr_auto_1.3fr_auto] lg:items-end"
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={ids.where}>Where to?</Label>
        <Input
          id={ids.where}
          value={search.destination}
          maxLength={100}
          placeholder="Kolkata, Jaipur, Singapore…"
          onChange={(e) => set("destination", e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={ids.when}>When</Label>
        <DateRangePicker
          id={ids.when}
          value={search.dates}
          onChange={(range) => set("dates", range)}
          fromDate={localDate(today)}
          toDate={localDate(addMonthsIso(today, LIMITS.maxMonthsAhead))}
          placeholder="Pick dates"
          aria-invalid={problems.dates ? true : undefined}
          aria-describedby={problems.dates ? `${ids.when}-error` : undefined}
          className="w-full"
        />
        {problems.dates && (
          <p id={`${ids.when}-error`} className="text-small text-coral-700">
            {problems.dates}
          </p>
        )}
      </div>
      <Stepper
        label="Travellers"
        value={search.travellers}
        onChange={(n) => set("travellers", n)}
        min={LIMITS.minTravellers}
        max={LIMITS.maxTravellers}
      />
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={ids.budget}>Budget</Label>
        <div className="flex gap-2">
          <Select value={search.currency} onValueChange={(c) => set("currency", c as Currency)}>
            <SelectTrigger aria-label="Currency" className="h-11 w-24">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {CURRENCIES.map((c) => (
                <SelectItem key={c} value={c}>
                  {c}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Input
            id={ids.budget}
            inputMode="decimal"
            placeholder="25000"
            value={search.budget}
            onChange={(e) => set("budget", e.target.value)}
            aria-invalid={problems.budget ? true : undefined}
            aria-describedby={problems.budget ? `${ids.budget}-error` : undefined}
          />
        </div>
        {problems.budget && (
          <p id={`${ids.budget}-error`} className="text-small text-coral-700">
            {problems.budget}
          </p>
        )}
      </div>
      <Button type="submit" size="lg" className="sm:col-span-2 lg:col-span-1">
        Plan my trip
        <ArrowRight aria-hidden="true" />
      </Button>
    </form>
  );
}
