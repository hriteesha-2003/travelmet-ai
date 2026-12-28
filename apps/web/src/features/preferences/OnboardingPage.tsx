import { m } from "motion/react";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { PANEL } from "@/design-system/motion/tokens";
import { Button } from "@/design-system/primitives/button";
import { toast } from "@/design-system/primitives/toast";
import { safeNext } from "@/features/auth/next";
import type { Preferences } from "@/lib/api/generated";
import { useStill } from "@/lib/use-media";

import { PreferenceControl } from "./PreferenceControl";
import { answerText, QUESTIONS, STEPS } from "./questions";
import { NO_PREFERENCES, type PreferenceField, useSavePreferences } from "./preferences";

const EMPTY: Record<PreferenceField, Required<Preferences>[PreferenceField]> = NO_PREFERENCES;

/**
 * S3 Onboarding (T-106, PREF-01): one question per step, with Back and Skip, then a
 * review of the answers. Shown after sign-up. "Skip for now" leaves without saving, so
 * new trips keep the form's defaults; saved answers pre-fill new trips (PREF-03).
 */
export function OnboardingPage() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next")) ?? "/dashboard";
  const navigate = useNavigate();
  const [step, setStep] = useState(0);
  const [answers, setAnswers] = useState<Required<Preferences>>(NO_PREFERENCES);
  const save = useSavePreferences();
  const headingId = useId();
  const hintId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const review = step === STEPS.length;
  const field = STEPS[step];
  // Each step slides in from the side it came from: Next from the right, Back from the
  // left (T-405, §14's motion map). The first step and reduced motion simply appear.
  const still = useStill();
  const [moved, setMoved] = useState({ step, by: 0 });
  if (moved.step !== step) setMoved({ step, by: step > moved.step ? 1 : -1 });
  const enter = still || moved.by === 0 ? false : { opacity: 0, x: 24 * moved.by };

  // A new question is a new page for a screen reader: move focus to its heading.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    heading.current?.focus();
  }, [step]);

  function skip(f: PreferenceField) {
    setAnswers((a) => ({ ...a, [f]: EMPTY[f] }));
    setStep((s) => s + 1);
  }

  function onSave() {
    save.mutate(answers, {
      onSuccess: () => {
        toast.success("Preferences saved. New trips start with them.");
        navigate(next, { replace: true });
      },
    });
  }

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between gap-4 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <span className="font-display text-h3 text-ink-900">Travelmet AI</span>
        <Button variant="ghost" size="sm" asChild>
          <Link to={next} replace>
            Skip for now
          </Link>
        </Button>
      </header>

      <main id="main" className="outline-none mx-auto flex max-w-2xl flex-col gap-8 px-4 py-10 sm:px-6">
        <div className="flex flex-col gap-2">
          <p className="text-small text-ink-600">
            {review ? "Review" : `Question ${step + 1} of ${STEPS.length}`}
          </p>
          <div
            role="progressbar"
            aria-label="Onboarding progress"
            aria-valuemin={0}
            aria-valuemax={STEPS.length}
            aria-valuenow={step}
            aria-valuetext={review ? "All questions answered" : `Question ${step + 1} of ${STEPS.length}`}
            className="h-2 overflow-hidden rounded-full bg-tint-200"
          >
            <div
              className="h-full rounded-full bg-brand-600 transition-[width] duration-(--duration-panel) ease-soft"
              style={{ width: `${(step / STEPS.length) * 100}%` }}
            />
          </div>
        </div>

        {field && (
          <m.section key={step} initial={enter} animate={{ opacity: 1, x: 0 }} transition={PANEL} className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <h1 ref={heading} id={headingId} tabIndex={-1} className="font-display text-h1 text-ink-900 outline-none">
                {QUESTIONS[field].title}
              </h1>
              {QUESTIONS[field].hint && (
                <p id={hintId} className="text-ink-600">
                  {QUESTIONS[field].hint}
                </p>
              )}
            </div>
            <PreferenceControl
              field={field}
              value={answers}
              onChange={setAnswers}
              labelledBy={headingId}
              describedBy={QUESTIONS[field].hint ? hintId : undefined}
            />
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" onClick={() => setStep((s) => s - 1)} disabled={step === 0}>
                Back
              </Button>
              <Button variant="ghost" onClick={() => skip(field)}>
                Skip this question
              </Button>
              <Button className="ml-auto" onClick={() => setStep((s) => s + 1)}>
                Next
              </Button>
            </div>
          </m.section>
        )}

        {review && (
          <m.section key="review" initial={enter} animate={{ opacity: 1, x: 0 }} transition={PANEL} className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <h1 ref={heading} tabIndex={-1} className="font-display text-h1 text-ink-900 outline-none">
                Your preferences
              </h1>
              <p className="text-ink-600">
                New trips start with these. You can change them on any trip, and here later on your profile.
              </p>
            </div>
            <dl className="divide-y divide-line rounded-card border border-line bg-surface">
              {STEPS.map((f, i) => (
                <div key={f} className="flex flex-col gap-1 px-4 py-3 sm:flex-row sm:items-center sm:gap-4">
                  <dt className="text-small text-ink-600 sm:w-36 sm:shrink-0">{QUESTIONS[f].label}</dt>
                  {/* The button sits in the <dd>: a <dl> group holds only <dt> and <dd>. */}
                  <dd className="flex min-w-0 flex-1 items-center justify-between gap-4 text-ink-900">
                    <span className="min-w-0 flex-1 break-words">{answerText(f, answers)}</span>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setStep(i)}
                      aria-label={`Change ${QUESTIONS[f].label.toLowerCase()}`}
                    >
                      Change
                    </Button>
                  </dd>
                </div>
              ))}
            </dl>
            {save.isError && (
              <p role="alert" className="rounded-md border border-coral-500/50 bg-coral-500/10 px-4 py-3 text-ink-900">
                Your preferences couldn't be saved. {save.error.message} Please try again.
              </p>
            )}
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" onClick={() => setStep(STEPS.length - 1)}>
                Back
              </Button>
              <Button className="ml-auto" onClick={onSave} loading={save.isPending}>
                Save preferences
              </Button>
            </div>
          </m.section>
        )}
      </main>
    </div>
  );
}
