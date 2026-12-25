import { ThumbsDown, ThumbsUp } from "lucide-react";

import { cn } from "@/lib/utils";

import { sendError } from "@/features/assistant/useAssistant";

import {
  REASON_TEXT,
  REASONS,
  targetKey,
  useRate,
  useRatings,
  type Rating,
  type Reason,
  type Target,
} from "./feedback";

const THUMB =
  "inline-flex size-11 items-center justify-center rounded-full border text-ink-900 outline-none transition-colors focus-visible:ring-[3px] focus-visible:ring-ring disabled:opacity-50 sm:size-9 [&_svg]:size-4";

/**
 * FeedbackThumbs (§14, PERS-01): thumbs up or down on a stop, a plan or an assistant
 * reply, then an optional reason from that rating's own list. A choice is saved at
 * once; choosing again replaces it.
 */
export function FeedbackThumbs({
  tripId,
  target,
  subject,
  className,
}: {
  tripId: string;
  target: Target;
  /** What is rated, for the buttons' names: "Amber Fort", "this plan", "this answer". */
  subject: string;
  className?: string;
}) {
  const ratings = useRatings(tripId);
  const rate = useRate(tripId);
  const saved = ratings.data?.get(targetKey(target));
  const current = saved?.rating ?? null;

  const send = (rating: Rating, reason: Reason | null = null) => rate.mutate({ target, rating, reason });
  const thumb = (rating: Rating) => {
    const pressed = current === rating;
    const Icon = rating === "up" ? ThumbsUp : ThumbsDown;
    return (
      <button
        type="button"
        aria-pressed={pressed}
        aria-label={`Thumbs ${rating} for ${subject}`}
        disabled={rate.isPending || ratings.isPending}
        onClick={() => !pressed && send(rating)}
        className={cn(
          THUMB,
          pressed ? "border-ink-900 bg-ink-900 text-paper" : "border-line bg-surface hover:bg-accent",
        )}
      >
        <Icon aria-hidden="true" />
      </button>
    );
  };

  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <div role="group" aria-label={`Rate ${subject}`} className="flex items-center gap-2">
        {thumb("up")}
        {thumb("down")}
        {saved && (
          <span role="status" className="text-caption text-ink-600">
            Saved
          </span>
        )}
      </div>
      {current && (
        <div role="group" aria-label="Why? (optional)" className="flex flex-wrap items-center gap-1.5">
          <span aria-hidden="true" className="text-caption text-ink-600">
            Why? (optional)
          </span>
          {REASONS[target.type][current].map((reason) => {
            const chosen = saved?.reason === reason;
            return (
              <button
                key={reason}
                type="button"
                aria-pressed={chosen}
                disabled={rate.isPending}
                onClick={() => send(current, chosen ? null : reason)}
                className={cn(
                  "min-h-11 rounded-full border px-3 text-caption outline-none focus-visible:ring-[3px] focus-visible:ring-ring disabled:opacity-50 sm:min-h-8",
                  chosen
                    ? "border-ink-900 bg-ink-900 text-paper"
                    : "border-line bg-surface text-ink-900 hover:bg-accent",
                )}
              >
                {REASON_TEXT[reason]}
              </button>
            );
          })}
        </div>
      )}
      {rate.error && (
        <p role="alert" className="text-small text-destructive">
          {sendError(rate.error)}
        </p>
      )}
    </div>
  );
}
