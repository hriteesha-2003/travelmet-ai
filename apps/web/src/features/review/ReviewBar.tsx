import { AlertTriangle, Check, X } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { Checkbox } from "@/design-system/primitives/checkbox";
import { Label } from "@/design-system/primitives/label";
import { ApiError } from "@/lib/api/client";
import type { Issue, VersionRead } from "@/lib/api/generated";

import { isTerminal, outcomeOf, useFollowJob, useSubmitReview } from "./useReview";

type Decision = "approve" | "reject";

const DECIDED: Partial<Record<VersionRead["status"], string>> = {
  approved: "You approved this plan.",
  rejected: "You rejected this plan.",
  superseded: "A newer plan replaced this one.",
};

const SEVERITY_ORDER: Record<Issue["severity"], number> = { critical: 0, warning: 1, info: 2 };

/** The `needs_review` issue panel (S7): each problem the checks found, worst first. */
function IssuePanel({ issues }: { issues: Issue[] }) {
  const sorted = [...issues].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  return (
    <section aria-labelledby="review-issues" className="rounded-card border border-amber-500/50 bg-amber-500/10 p-4">
      <h2 id="review-issues" className="flex items-center gap-2 text-body font-medium text-ink-900">
        <AlertTriangle aria-hidden="true" className="size-4 text-ink-900" />
        This plan needs your review
      </h2>
      <ul className="mt-2 flex flex-col gap-1 text-small text-ink-900">
        {sorted.map((issue, i) => (
          <li key={i}>
            {issue.day != null && <span className="font-medium">Day {issue.day}: </span>}
            {issue.message}
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * The sticky review bar (S7, ITIN-03): Approve · Reject. Approving a `needs_review`
 * plan needs "I understand these issues" ticked; the server checks it again. The
 * decision is applied by a `resume_review` job; its events give the outcome.
 */
export function ReviewBar({ version }: { version: VersionRead }) {
  const ackId = useId();
  const [acknowledged, setAcknowledged] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [pending, setPending] = useState<Decision | null>(null);
  const submit = useSubmitReview(version.id);
  const job = useFollowJob(jobId, { tripId: version.trip_id, versionId: version.id });

  const needsReview = version.status === "needs_review";
  const running = submit.isPending || (jobId !== null && !isTerminal(job.data));
  const outcome = job.data ? outcomeOf(job.data) : null;
  const failed = job.data?.status === "failed" || job.data?.status === "cancelled";

  const decide = (decision: Decision) => {
    setPending(decision);
    setJobId(null);
    submit.mutate(
      { decision, acknowledge_issues: decision === "approve" && needsReview && acknowledged },
      { onSuccess: (accepted) => setJobId(accepted.job_id) },
    );
  };

  const submitError = submit.error
    ? submit.error instanceof ApiError
      ? submit.error.message
      : "Something went wrong. Please try again."
    : null;
  const decided = DECIDED[version.status];
  const succeeded = job.data?.status === "succeeded";

  return (
    <div className="sticky bottom-0 flex flex-col gap-3 border-t border-line bg-surface p-4 shadow-sm">
      {needsReview && !succeeded && <IssuePanel issues={version.issues ?? []} />}
      <p role="status" aria-live="polite" className="text-small text-ink-900">
        {running
          ? pending === "approve"
            ? "Approving your plan…"
            : "Rejecting your plan…"
          : (outcome ?? (decided && !jobId ? decided : ""))}
      </p>
      {(submitError || (failed && outcome)) && (
        <p role="alert" className="text-small text-coral-700">
          {submitError ?? outcome}
        </p>
      )}
      {!decided && !succeeded && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          {needsReview ? (
            <div className="flex items-center gap-2">
              <Checkbox
                id={ackId}
                checked={acknowledged}
                onCheckedChange={(checked) => setAcknowledged(checked === true)}
                disabled={running}
              />
              <Label htmlFor={ackId}>I understand these issues</Label>
            </div>
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <Button
              variant="secondary"
              onClick={() => decide("reject")}
              disabled={running}
              loading={running && pending === "reject"}
            >
              {!(running && pending === "reject") && <X aria-hidden="true" />}
              Reject
            </Button>
            <Button
              onClick={() => decide("approve")}
              disabled={running || (needsReview && !acknowledged)}
              loading={running && pending === "approve"}
            >
              {!(running && pending === "approve") && <Check aria-hidden="true" />}
              Approve
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
