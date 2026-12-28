import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { DateRangePicker } from "@/design-system/primitives/date-range-picker";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@/design-system/primitives/drawer";
import { Input } from "@/design-system/primitives/input";
import { Label } from "@/design-system/primitives/label";
import {
  RadioCard,
  RadioCardGroup,
} from "@/design-system/primitives/radio-card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/design-system/primitives/select";
import { Stepper } from "@/design-system/primitives/stepper";
import { Textarea } from "@/design-system/primitives/textarea";
import { toast } from "@/design-system/primitives/toast";
import { ToggleChip } from "@/design-system/primitives/chip";
import { DestinationCombobox } from "@/features/destinations/DestinationCombobox";
import { placeLabel } from "@/features/destinations/place-label";
import { useCoverageCheck } from "@/features/destinations/useCoverageCheck";
import { ApiError, apiFetch } from "@/lib/api/client";
import { ErrorState } from "@/design-system/primitives/states";
import { useTrip } from "./useTrips";
import type { PreferencesRead, Trip, TripCreate } from "@/lib/api/generated";
import { PageLoading } from "@/app/PageLoading";
import { formFromPreferences, usePreferences } from "@/features/preferences/preferences";

import { BudgetSuggestion } from "./BudgetSuggestion";
import { ChoiceChips } from "./ChoiceChips";
import { prefillFrom } from "./handoff";
import {
  CURRENCIES,
  INTERESTS,
  LIMITS,
  PACES,
  STAY_TIERS,
  STYLES,
  TRANSPORTS,
  startDateWindow,
  type Currency,
  type Interest,
  type Pace,
  type StayTier,
} from "./rules";
import {
  CONTROL_ORDER,
  EMPTY_FORM,
  INTEREST_LABEL,
  PACE_LABEL,
  STAY_LABEL,
  STYLE_LABEL,
  TRANSPORT_LABEL,
  byControl,
  editBody,
  formFromTrip,
  localDate,
  serverFieldErrors,
  toRequest,
  tripDays,
  type FormControl,
  type OwnCosts,
  type TripForm,
  takesOwnCosts,
} from "./trip-form";
import { TripSummary } from "./TripSummary";
import { useMaxDays } from "./useTripLimits";

const browserTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

function Section({
  title,
  step,
  children,
}: {
  title: string;
  step: number;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="flex flex-col gap-6 rounded-card border border-line bg-surface p-5 sm:p-6"
    >
      <h2 id={id} className="font-display text-h3 text-ink-900">
        <span className="mr-2 text-ink-600 tabular">{step}.</span>
        {title}
      </h2>
      {children}
    </section>
  );
}

type FieldProps = {
  control: FormControl;
  label: string;
  labelId?: string;
  htmlFor?: string;
  hint?: string;
  error?: string;
  children: (describedBy: string | undefined) => ReactNode;
};

/** Label, control, hint and error, wired for screen readers; data-control finds it on submit. */
function Field({
  control,
  label,
  labelId,
  htmlFor,
  hint,
  error,
  children,
}: FieldProps) {
  const id = useId();
  const describedBy =
    [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(" ") ||
    undefined;
  return (
    <div data-control={control} className="flex flex-col gap-1.5">
      <Label id={labelId} htmlFor={htmlFor}>
        {label}
      </Label>
      {children(describedBy)}
      {hint && (
        <p id={`${id}-hint`} className="text-small text-ink-600">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="text-small text-coral-700">
          {error}
        </p>
      )}
    </div>
  );
}

const OWN_COSTS: { key: keyof OwnCosts; label: string; hint: string }[] = [
  { key: "stay", label: "Stay per night", hint: "For everyone, all rooms together" },
  { key: "food", label: "Food per person per day", hint: "Each traveller" },
  { key: "transport", label: "Local transport per day", hint: "For everyone" },
];

/**
 * TRIP-09 (T-214): a place we have no prices for can still get a budget, from the
 * traveller's own figures. Each is optional; the budget marks them "Your estimate" and
 * leaves entry fees unknown, never guessed.
 */
function OwnCostFields({
  costs,
  currency,
  error,
  onChange,
}: {
  costs: OwnCosts;
  currency: Currency;
  error: string | undefined;
  onChange: (costs: OwnCosts) => void;
}) {
  const id = useId();
  return (
    <fieldset
      data-control="costs"
      aria-describedby={[`${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ")}
      className="flex flex-col gap-3 rounded-card border border-line p-4"
    >
      <legend className="px-1 text-body font-medium text-ink-900">Your own cost estimates (optional)</legend>
      <p id={`${id}-hint`} className="text-small text-ink-600">
        We have no prices for this place. Add what you expect to spend, in {currency}, and the budget will add it
        up, marked as your estimate. Leave any blank to show it as unknown.
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        {OWN_COSTS.map(({ key, label, hint }) => (
          <div key={key} className="flex flex-col gap-1">
            <Label htmlFor={`${id}-${key}`}>{label}</Label>
            <Input
              id={`${id}-${key}`}
              inputMode="decimal"
              value={costs[key]}
              onChange={(e) => onChange({ ...costs, [key]: e.target.value })}
              aria-describedby={`${id}-${key}-hint`}
              aria-invalid={error ? true : undefined}
              className="h-11 tabular"
              autoComplete="off"
            />
            <p id={`${id}-${key}-hint`} className="text-caption text-ink-600">
              {hint}
            </p>
          </div>
        ))}
      </div>
      {error && (
        <p id={`${id}-error`} className="text-small text-coral-700">
          {error}
        </p>
      )}
    </fieldset>
  );
}

/**
 * S5 Create trip (T-110, TRIP-01, TRIP-02). One page in three sections with a live
 * summary: a sticky card on wide screens, a bottom sheet on phones. The form checks the
 * same rules as the API before sending, and shows the API's field errors if it disagrees.
 *
 * It starts from the user's saved preferences (PREF-03, T-106), so it waits for them.
 * If they can't be read, the form starts from its own defaults.
 */
export function CreateTripPage() {
  const preferences = usePreferences();
  if (preferences.isPending) return <PageLoading />;
  return <CreateTripForm preferences={preferences.data?.saved_at ? preferences.data : null} />;
}

/**
 * Edit a saved trip's details (TRIP-05, T-210): the same form and rules, starting from
 * the trip. Changing what a plan was made from marks the plan out of date (the API
 * decides, from what actually changed).
 */
export function EditTripPage() {
  const { tripId = "" } = useParams();
  const trip = useTrip(tripId);
  if (trip.isPending) return <PageLoading />;
  if (!trip.data) {
    const notFound = trip.error instanceof ApiError && trip.error.status === 404;
    return (
      <main id="main" className="mx-auto max-w-3xl px-6 py-10 outline-none">
        <ErrorState
          title={notFound ? "We couldn't find this trip" : "We couldn't load this trip"}
          description={notFound ? undefined : "Please try again in a moment."}
          requestId={trip.error instanceof ApiError ? trip.error.requestId : null}
        />
      </main>
    );
  }
  return <CreateTripForm preferences={null} editing={trip.data} />;
}

function CreateTripForm({ preferences, editing }: { preferences: PreferencesRead | null; editing?: Trip }) {
  const [params] = useSearchParams();
  // A search handed over from the landing page (S1, T-132), or ?destination= from a suggestion.
  // It wins over saved preferences: it's what the user just asked for.
  const [handoff] = useState(() => prefillFrom(params));
  const [form, setForm] = useState<TripForm>(() =>
    editing
      ? formFromTrip(editing)
      : { ...EMPTY_FORM, ...formFromPreferences(preferences ?? undefined), ...handoff.form },
  );
  // TRIP-08: the picked place's Map-only / Insufficient tier, counted by the API (T-134).
  const coverage = useCoverageCheck(form.destination);
  const maxDays = useMaxDays(); // 7, or 14 with long trips on (TRIP-10, T-215)
  const shown: TripForm = { ...form, destination: coverage.place };
  const [submitted, setSubmitted] = useState(false);
  const [serverErrors, setServerErrors] = useState<
    Partial<Record<FormControl, string>>
  >({});
  const formRef = useRef<HTMLFormElement>(null);
  const navigate = useNavigate();
  const suggested = handoff.query;
  const queryClient = useQueryClient();
  const ids = {
    origin: useId(),
    budget: useId(),
    notes: useId(),
    style: useId(),
    interests: useId(),
    transport: useId(),
    pace: useId(),
    stay: useId(),
    dates: useId(),
  };

  const save = useMutation({
    mutationFn: (body: TripCreate) =>
      editing
        ? apiFetch<Trip>(`/trips/${editing.id}`, { method: "PATCH", body: JSON.stringify(editBody(body, editing)) })
        : apiFetch<Trip>("/trips", { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (trip) => {
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
      if (editing) {
        queryClient.setQueryData(["trip", trip.id], trip);
        toast.success(
          trip.out_of_date && !editing.out_of_date
            ? "Trip details saved. The plan was made before this change: plan again to match it."
            : "Trip details saved.",
        );
        navigate(`/trips/${trip.id}`);
        return;
      }
      toast.success(`Trip to ${trip.destination.name} saved as a draft.`);
      navigate("/dashboard");
    },
    onError: (error) => {
      const fields = serverFieldErrors(error);
      if (fields) {
        const mapped = byControl(fields);
        setServerErrors(mapped);
        focusFirst(mapped);
      }
    },
  });

  // Errors appear after the first try to save, then follow every change.
  const clientErrors = submitted
    ? byControl(toRequest(form, new Date(), takesOwnCosts(shown.destination), maxDays).errors)
    : {};
  const errors = { ...serverErrors, ...clientErrors };
  const errorCount = Object.keys(errors).length;

  function update<K extends keyof TripForm>(key: K, value: TripForm[K]) {
    setForm((f) => ({ ...f, [key]: value }));
    // A changed field drops the API's complaint about it; the currency belongs to the budget.
    const control: FormControl =
      key === "currency" ? "budget" : (key as FormControl);
    setServerErrors((e) => {
      const next = { ...e };
      delete next[control];
      return next;
    });
  }

  function focusFirst(found: Partial<Record<FormControl, string>>) {
    const first = CONTROL_ORDER.find((c) => found[c]);
    const box =
      first && formRef.current?.querySelector(`[data-control="${first}"]`);
    // Only things a keyboard can reach: cmdk's wrapper has tabindex="-1" and must be skipped.
    const target = box?.querySelector<HTMLElement>(
      'input:not([type=hidden]), textarea, button, [tabindex]:not([tabindex="-1"])',
    );
    target?.focus();
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitted(true);
    setServerErrors({});
    const { body, errors: found } = toRequest(form, new Date(), takesOwnCosts(shown.destination), maxDays);
    if (Object.keys(found).length) {
      focusFirst(byControl(found));
      return;
    }
    save.mutate(body);
  }

  const dateWindow = startDateWindow(
    form.destination?.time_zone.value ?? browserTimeZone(),
    new Date(),
  );
  const days = tripDays(form.dates);

  const submitButton = (
    <Button
      type="submit"
      form="create-trip"
      size="lg"
      className="w-full"
      loading={save.isPending}
    >
      {editing ? "Save changes" : "Save trip"}
    </Button>
  );

  return (
    <div className="min-h-screen">
      <header className="flex items-center gap-4 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Button variant="ghost" size="sm" asChild>
          <Link to={editing ? `/trips/${editing.id}` : "/dashboard"}>
            <ArrowLeft aria-hidden="true" />
            {editing ? "Back to the trip" : "Dashboard"}
          </Link>
        </Button>
        <span className="font-display text-h3 text-ink-900">Travelmet AI</span>
      </header>

      <main id="main" className="outline-none mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <h1 className="font-display text-h1 text-ink-900">{editing ? "Edit your trip" : "Plan a trip"}</h1>
        <p className="mt-2 text-ink-600">
          {editing
            ? "Changing the destination, dates, travellers or budget marks the current plan out of date."
            : "Tell us the basics. You'll review the plan before anything is final."}
        </p>
        {preferences && (
          <p className="mt-2 text-small text-ink-600">
            Started from your saved preferences. Changes here apply to this trip only.
          </p>
        )}

        {submitted && errorCount > 0 && (
          <p
            role="alert"
            className="mt-6 rounded-md border border-coral-500/50 bg-coral-500/10 px-4 py-3 text-ink-900"
          >
            {errorCount === 1
              ? "One field needs attention."
              : `${errorCount} fields need attention.`}
          </p>
        )}
        {save.isError && !serverFieldErrors(save.error) && (
          <p
            role="alert"
            className="mt-6 rounded-md border border-coral-500/50 bg-coral-500/10 px-4 py-3 text-ink-900"
          >
            Your trip couldn't be saved. {save.error.message} Please try again.
          </p>
        )}

        <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <form
            id="create-trip"
            ref={formRef}
            noValidate
            onSubmit={onSubmit}
            className="flex flex-col gap-6"
          >
            <Section step={1} title="Where & when">
              <div data-control="destination">
                <DestinationCombobox
                  initialQuery={suggested}
                  value={shown.destination}
                  checkingCoverage={coverage.checking}
                  onChange={(place) => update("destination", place)}
                  error={errors.destination}
                />
              </div>
              <Field
                control="dates"
                label="Dates"
                labelId={ids.dates}
                hint={`${LIMITS.minDays} to ${maxDays} days. Dates follow the destination's calendar.`}
                error={errors.dates}
              >
                {(describedBy) => (
                  <DateRangePicker
                    aria-describedby={describedBy}
                    aria-invalid={errors.dates ? true : undefined}
                    value={form.dates}
                    onChange={(range) => update("dates", range)}
                    fromDate={
                      dateWindow ? localDate(dateWindow.from) : undefined
                    }
                    toDate={dateWindow ? localDate(dateWindow.to) : undefined}
                    placeholder="Pick start and end dates"
                    className="w-full sm:w-80"
                  />
                )}
              </Field>
              <Field
                control="origin"
                label="Starting from (optional)"
                htmlFor={ids.origin}
                hint="Shown on your trip only. Travel to the destination isn't planned or costed."
                error={errors.origin}
              >
                {(describedBy) => (
                  <Input
                    id={ids.origin}
                    value={form.origin}
                    maxLength={LIMITS.maxOrigin}
                    onChange={(e) => update("origin", e.target.value)}
                    aria-describedby={describedBy}
                    aria-invalid={errors.origin ? true : undefined}
                    className="h-11 sm:w-80"
                    autoComplete="off"
                  />
                )}
              </Field>
            </Section>

            <Section step={2} title="Who & budget">
              <div data-control="travellers" className="flex flex-col gap-1.5">
                <Stepper
                  label="Travellers"
                  value={form.travellers}
                  onChange={(n) => update("travellers", n)}
                  min={LIMITS.minTravellers}
                  max={LIMITS.maxTravellers}
                />
                {errors.travellers && (
                  <p className="text-small text-coral-700">
                    {errors.travellers}
                  </p>
                )}
              </div>
              <Field
                control="budget"
                label="Budget for the whole trip"
                htmlFor={ids.budget}
                hint="Spending at the destination: stays, food, local travel and tickets. Not flights or trains there."
                error={errors.budget}
              >
                {(describedBy) => (
                  <div className="flex gap-2">
                    <Select
                      value={form.currency}
                      onValueChange={(c) => update("currency", c as Currency)}
                    >
                      <SelectTrigger
                        aria-label="Currency"
                        className="h-11 w-28"
                      >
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
                      value={form.budget}
                      onChange={(e) => update("budget", e.target.value)}
                      aria-describedby={describedBy}
                      aria-invalid={errors.budget ? true : undefined}
                      className="h-11 tabular sm:w-52"
                      autoComplete="off"
                    />
                  </div>
                )}
              </Field>
              <BudgetSuggestion
                band={preferences?.budget_band}
                form={shown}
                onUse={(budget, currency) => {
                  update("currency", currency);
                  update("budget", budget);
                }}
              />
              {takesOwnCosts(shown.destination) && (
                <OwnCostFields
                  costs={form.costs}
                  currency={form.currency}
                  error={errors.costs}
                  onChange={(costs) => update("costs", costs)}
                />
              )}
            </Section>

            <Section step={3} title="Style & interests">
              <Field
                control="style"
                label="Travel style"
                labelId={ids.style}
                error={errors.style}
              >
                {(describedBy) => (
                  <ChoiceChips
                    aria-labelledby={ids.style}
                    aria-describedby={describedBy}
                    aria-invalid={errors.style ? true : undefined}
                    options={STYLES}
                    labels={STYLE_LABEL}
                    value={form.style}
                    onChange={(s) => update("style", s)}
                  />
                )}
              </Field>
              <Field
                control="interests"
                label="Interests"
                labelId={ids.interests}
                hint={`Pick 1 to ${LIMITS.maxInterests}. Every stop in your plan says which one it fits.`}
                error={errors.interests}
              >
                {(describedBy) => (
                  <div
                    role="group"
                    aria-labelledby={ids.interests}
                    aria-describedby={describedBy}
                    className="flex flex-wrap gap-2"
                  >
                    {INTERESTS.map((interest) => {
                      const on = form.interests.includes(interest);
                      return (
                        <ToggleChip
                          key={interest}
                          pressed={on}
                          onPressedChange={(pressed) =>
                            update(
                              "interests",
                              pressed
                                ? [...form.interests, interest]
                                : form.interests.filter(
                                    (i): i is Interest => i !== interest,
                                  ),
                            )
                          }
                        >
                          {INTEREST_LABEL[interest]}
                        </ToggleChip>
                      );
                    })}
                  </div>
                )}
              </Field>
              <Field
                control="pace"
                label="Pace"
                labelId={ids.pace}
                error={errors.pace}
              >
                {(describedBy) => (
                  <RadioCardGroup
                    aria-labelledby={ids.pace}
                    aria-describedby={describedBy}
                    value={form.pace}
                    onValueChange={(p) => update("pace", p as Pace)}
                  >
                    {PACES.map((p) => (
                      <RadioCard
                        key={p}
                        value={p}
                        title={PACE_LABEL[p].title}
                        description={PACE_LABEL[p].description}
                      />
                    ))}
                  </RadioCardGroup>
                )}
              </Field>
              <Field
                control="stayTier"
                label="Where you'll stay"
                labelId={ids.stay}
                error={errors.stayTier}
              >
                {(describedBy) => (
                  <RadioCardGroup
                    aria-labelledby={ids.stay}
                    aria-describedby={describedBy}
                    value={form.stayTier}
                    onValueChange={(s) => update("stayTier", s as StayTier)}
                  >
                    {STAY_TIERS.map((s) => (
                      <RadioCard
                        key={s}
                        value={s}
                        title={STAY_LABEL[s].title}
                        description={STAY_LABEL[s].description}
                      />
                    ))}
                  </RadioCardGroup>
                )}
              </Field>
              <Field
                control="transport"
                label="Getting around"
                labelId={ids.transport}
                error={errors.transport}
              >
                {(describedBy) => (
                  <ChoiceChips
                    aria-labelledby={ids.transport}
                    aria-describedby={describedBy}
                    options={TRANSPORTS}
                    labels={TRANSPORT_LABEL}
                    value={form.transport}
                    onChange={(t) => update("transport", t)}
                  />
                )}
              </Field>
              <Field
                control="notes"
                label="Notes (optional)"
                htmlFor={ids.notes}
                hint={`Anything the plan should consider. Don't include personal details. ${form.notes.length}/${LIMITS.maxNotes}`}
                error={errors.notes}
              >
                {(describedBy) => (
                  <Textarea
                    id={ids.notes}
                    rows={3}
                    value={form.notes}
                    onChange={(e) => update("notes", e.target.value)}
                    aria-describedby={describedBy}
                    aria-invalid={errors.notes ? true : undefined}
                  />
                )}
              </Field>
            </Section>
          </form>

          {/* Wide screens: the summary sits beside the form and follows the scroll. */}
          <aside aria-label="Trip summary" className="hidden lg:block">
            <div className="sticky top-6 flex flex-col gap-5 rounded-card border border-line bg-surface p-5 shadow-sm">
              <h2 className="font-display text-h3 text-ink-900">Your trip</h2>
              <TripSummary form={shown} checkingCoverage={coverage.checking} />
              {submitButton}
            </div>
          </aside>
        </div>

        {/* Phones and tablets: a bar at the bottom opens the summary as a sheet. Sticky,
            not fixed, so the page's fade-and-rise can't carry it away (T-405). */}
        <div className="sticky bottom-0 z-10 -mx-4 -mb-8 mt-8 flex items-center gap-3 border-t border-line bg-surface px-4 py-3 sm:-mx-6 sm:px-6 lg:hidden">
          <p className="min-w-0 flex-1 truncate text-small text-ink-900">
            {form.destination
              ? placeLabel(form.destination)
              : "No destination yet"}
            {days ? ` · ${days} ${days === 1 ? "day" : "days"}` : ""}
          </p>
          <Drawer>
            <DrawerTrigger asChild>
              <Button variant="secondary">Review</Button>
            </DrawerTrigger>
            <DrawerContent>
              <DrawerHeader>
                <DrawerTitle>Your trip</DrawerTitle>
                <DrawerDescription>
                  Check the details before saving.
                </DrawerDescription>
              </DrawerHeader>
              <div className="max-h-[60vh] overflow-y-auto px-4">
                <TripSummary form={shown} checkingCoverage={coverage.checking} />
              </div>
              <DrawerFooter>{submitButton}</DrawerFooter>
            </DrawerContent>
          </Drawer>
          <Button
            type="submit"
            form="create-trip"
            loading={save.isPending}
            className="shrink-0"
          >
            Save
          </Button>
        </div>
      </main>
    </div>
  );
}
