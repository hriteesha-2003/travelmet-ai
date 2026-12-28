import { ArrowLeft, RotateCw, Square } from "lucide-react";
import { Link, useParams } from "react-router";

import { Button, buttonVariants } from "@/design-system/primitives/button";
import { Skeleton } from "@/design-system/primitives/skeleton";
import { ErrorState } from "@/design-system/primitives/states";
import { useIsDemo } from "@/features/auth/auth-context";
import { useTrip } from "@/features/trips/useTrips";
import { ApiError } from "@/lib/api/client";
import type { Trip } from "@/lib/api/generated";

import { ModelCalls } from "./ModelCalls";
import { StageIcon } from "./StageIcon";
import { canRetry, outcomeOfJob, type Outcome, type Stage } from "./stages";
import { startError, useCancelPlanning, useJobProgress, useStartPlanning } from "./usePlanning";

const STATE_NAME: Record<Stage["state"], string> = {
  running: "In progress",
  retrying: "Retrying",
  done: "Done",
  failed: "Failed",
};

function StageRow({ stage }: { stage: Stage }) {
  return (
    <li
      className="group relative flex gap-4 py-3 before:absolute before:top-12 before:-bottom-3 before:left-[1.0625rem] before:w-0.5 before:rounded-full before:bg-line last:before:hidden data-[state=done]:before:bg-brand-gradient"
      data-node={stage.node}
      data-state={stage.state}
    >
      {/* A stop on the route (§14): filled when its event has arrived, never before. */}
      <span className="relative z-10 flex size-9 shrink-0 items-center justify-center rounded-full border border-line bg-surface shadow-sm transition-shadow duration-(--duration-panel) group-data-[state=done]:border-moss-600/50 group-data-[state=failed]:border-coral-700 group-data-[state=retrying]:border-amber-500 group-data-[state=running]:border-brand-600 group-data-[state=running]:shadow-glow">
        <StageIcon state={stage.state} />
      </span>
      <div className="min-w-0 self-center">
        <p className={stage.state === "done" ? "text-small text-ink-600" : "text-body font-semibold text-ink-900"}>
          <span className="sr-only">{STATE_NAME[stage.state]}: </span>
          {stage.label}
        </p>
        {stage.detail && (
          <p className={stage.state === "failed" ? "text-small text-coral-700" : "text-small text-ink-900"}>
            {stage.detail}
          </p>
        )}
      </div>
    </li>
  );
}

/** The itinerary taking shape: one placeholder card per day, no invented content. */
function DaySkeletons({ days }: { days: number }) {
  return (
    <ol aria-hidden="true" className="mt-8 flex flex-col gap-3">
      {Array.from({ length: days }, (_, i) => (
        <li key={i} className="rounded-card border border-line bg-surface p-4">
          <p className="text-small text-ink-600">Day {i + 1}</p>
          <Skeleton className="mt-3 h-4 w-2/3" />
          <Skeleton className="mt-2 h-4 w-1/2" />
          <Skeleton className="mt-2 h-4 w-3/5" />
        </li>
      ))}
    </ol>
  );
}

/** T-208 (PLAN-10): stop planning. The worker finishes the stage it is on first. */
function CancelPlanning({ jobId }: { jobId: string }) {
  const cancel = useCancelPlanning(jobId);
  const asked = cancel.isSuccess && cancel.data.status !== "cancelled";
  if (asked) {
    return (
      <p role="status" className="mt-6 text-small text-ink-600">
        Stopping after the current step…
      </p>
    );
  }
  return (
    <div className="mt-6 flex flex-col items-start gap-2">
      <Button variant="secondary" size="sm" onClick={() => cancel.mutate()} loading={cancel.isPending}>
        {!cancel.isPending && <Square aria-hidden="true" />}
        Stop planning
      </Button>
      {cancel.error != null && <p className="text-small text-coral-700">{startError(cancel.error)}</p>}
    </div>
  );
}

function OutcomePanel({ outcome, tripId }: { outcome: Outcome; tripId: string }) {
  const retry = useStartPlanning(tripId, { replace: true });
  const demo = useIsDemo(); // read-only: can't start a plan (T-131)
  if (outcome.kind === "ready") {
    return (
      <section className="mt-8 flex flex-col items-start gap-3 rounded-card border border-moss-600/40 bg-surface p-5">
        <p className="text-body text-ink-900">{outcome.message}</p>
        <Link to={`/trips/${tripId}/review`} className={buttonVariants()}>
          Review your plan
        </Link>
      </section>
    );
  }
  const retryable = !demo && (outcome.kind === "cancelled" || canRetry(outcome.code));
  return (
    <section
      role="alert"
      className="mt-8 flex flex-col items-start gap-3 rounded-card border border-coral-500/40 bg-surface p-5"
    >
      <p className="text-body text-ink-900">{outcome.message}</p>
      {retry.error != null && <p className="text-small text-coral-700">{startError(retry.error)}</p>}
      {retryable ? (
        <div className="flex flex-wrap gap-3">
          <Button onClick={() => retry.mutate()} loading={retry.isPending}>
            {!retry.isPending && <RotateCw aria-hidden="true" />}
            {outcome.kind === "cancelled" ? "Plan again" : "Try again"}
          </Button>
          {outcome.kind === "cancelled" && (
            <Link to={`/trips/${tripId}`} className={buttonVariants({ variant: "secondary" })}>
              Back to the trip
            </Link>
          )}
        </div>
      ) : (
        <Link to="/dashboard" className={buttonVariants({ variant: "secondary" })}>
          Back to your trips
        </Link>
      )}
    </section>
  );
}

function PlanningView({ jobId, tripId, trip }: { jobId: string; tripId: string; trip: Trip | undefined }) {
  const { progress, job, error, polling } = useJobProgress(jobId);
  const outcome = progress.outcome ?? outcomeOfJob(job);
  const demo = useIsDemo(); // the API refuses the demo's cancel (§16.2)

  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <ErrorState
        title={notFound ? "We couldn't find this plan's progress" : "We couldn't follow this plan's progress"}
        description={notFound ? undefined : "Please try again in a moment."}
        requestId={error instanceof ApiError ? error.requestId : null}
      />
    );
  }

  return (
    <>
      <h1 className="font-display text-h1 text-ink-900">
        {trip ? `Planning your trip to ${trip.destination.name}` : "Planning your trip"}
      </h1>
      {progress.status && <p className="mt-1 text-small text-ink-600">{progress.status}</p>}
      {polling && !outcome && (
        <p className="mt-1 text-small text-ink-600">Live updates are interrupted; checking every few seconds.</p>
      )}
      {/* One polite update per completed stage, then the outcome (§S6). */}
      <p role="status" aria-live="polite" className="sr-only">
        {outcome?.message ?? progress.announcement ?? ""}
      </p>
      {progress.stages.length === 0 && !outcome ? (
        <p className="mt-6 text-body text-ink-600">Waiting for the planner to start…</p>
      ) : (
        <ol
          aria-label="Planning stages"
          className="mt-8 flex flex-col rounded-sheet border border-line bg-surface p-5 shadow-md sm:p-7"
        >
          {progress.stages.map((stage) => (
            <StageRow key={stage.node} stage={stage} />
          ))}
        </ol>
      )}
      {outcome ? (
        <>
          <OutcomePanel outcome={outcome} tripId={tripId} />
          <ModelCalls jobId={jobId} />
        </>
      ) : (
        <>
          {!demo && <CancelPlanning jobId={jobId} />}
          {trip && <DaySkeletons days={trip.days} />}
        </>
      )}
    </>
  );
}

/** S6 Planning in progress (T-126, PLAN-07): stage rows from the job's own events. */
export function PlanningPage() {
  const { tripId = "", jobId = "" } = useParams();
  const trip = useTrip(tripId);
  return (
    <div className="min-h-screen">
      <header className="glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Link to="/dashboard" className={buttonVariants({ variant: "ghost", size: "sm" })}>
          <ArrowLeft aria-hidden="true" />
          Your trips
        </Link>
      </header>
      <main id="main" className="outline-none mx-auto max-w-3xl px-6 py-10">
        {/* Keyed by job: "Try again" starts a new job, and its progress starts fresh. */}
        <PlanningView key={jobId} jobId={jobId} tripId={tripId} trip={trip.data} />
      </main>
    </div>
  );
}
