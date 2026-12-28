import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";

import { apiFetch } from "@/lib/api/client";
import type { Feedback, FeedbackList, Rate } from "@/lib/api/generated";

export type Target = Rate["target"];
export type Rating = Rate["rating"];
export type Reason = NonNullable<Rate["reason"]>;

/** The reasons each kind of rating may give: the API's own lists (app/modules/feedback/schemas.py). */
export const REASONS: Record<Target["type"], Record<Rating, Reason[]>> = {
  activity: {
    up: ["my_interest", "good_value"],
    down: ["not_my_interest", "too_expensive", "too_far", "wrong_information"],
  },
  itinerary: {
    up: ["my_interest", "good_value"],
    down: ["not_my_interest", "too_expensive", "too_rushed", "wrong_information"],
  },
  assistant_reply: { up: ["helpful"], down: ["not_helpful", "wrong_information"] },
};

export const REASON_TEXT: Record<Reason, string> = {
  my_interest: "Fits my interests",
  good_value: "Good value",
  helpful: "Helpful",
  not_my_interest: "Not my interest",
  too_expensive: "Too expensive",
  too_far: "Too far",
  too_rushed: "Too rushed",
  wrong_information: "Wrong information",
  not_helpful: "Not helpful",
};

/** One string per rated thing, as the API keys them: a stop is unique only within its version. */
export function targetKey(target: Target): string {
  if (target.type === "activity") return `activity:${target.version_id}:${target.id}`;
  if (target.type === "assistant_reply") return `assistant_reply:${target.trip_id}:${target.id}`;
  return `itinerary:${target.id}`;
}

export const feedbackKey = (tripId: string) => ["feedback", tripId] as const;

/** Where the plan's stops and the plan itself can be rated (PERS-01). Null: nowhere. */
export interface RatingScope {
  tripId: string;
  versionId: string;
}

export const RatingContext = createContext<RatingScope | null>(null);

export const useRatingScope = () => useContext(RatingContext);

/** The traveller's ratings of one trip's stops, plans and replies (`GET /feedback?trip_id=`), by target. */
export function useRatings(tripId: string) {
  return useQuery({
    queryKey: feedbackKey(tripId),
    queryFn: ({ signal }) => apiFetch<FeedbackList>(`/feedback?trip_id=${encodeURIComponent(tripId)}`, { signal }),
    select: (list) => new Map(list.items.map((item) => [targetKey(item.target), item])),
  });
}

/**
 * `POST /feedback`: the whole rating, replacing any earlier one of the same target. A
 * tap doesn't wait for the ratings already given to load. A read of them still under
 * way is cancelled, so its older answer can't overwrite the new rating. The list is
 * read again afterwards.
 */
export function useRate(tripId: string) {
  const queryClient = useQueryClient();
  const key = feedbackKey(tripId);
  return useMutation({
    mutationFn: (body: Rate) => apiFetch<Feedback>("/feedback", { method: "POST", body: JSON.stringify(body) }),
    onMutate: () => queryClient.cancelQueries({ queryKey: key }),
    onSuccess: (saved) => {
      queryClient.setQueryData<FeedbackList>(key, (list) => {
        const target = targetKey(saved.target);
        const others = (list?.items ?? []).filter((item) => targetKey(item.target) !== target);
        return { items: [saved, ...others] };
      });
      void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}
