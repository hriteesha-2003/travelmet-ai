import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/design-system/primitives/dialog";
import { ErrorState } from "@/design-system/primitives/states";
import { toast } from "@/design-system/primitives/toast";
import { sendError } from "@/features/assistant/useAssistant";
import { useIsDemo } from "@/features/auth/auth-context";
import { Section } from "@/features/profile/sections";
import { ApiError, apiFetch } from "@/lib/api/client";
import type { Signal, SignalsRead } from "@/lib/api/generated";

import { kindName, placeList } from "./kinds";

const signalsKey = ["signals"] as const;

function Learned({ signal }: { signal: Signal }) {
  const more = signal.direction === "more";
  const places = more ? signal.up : signal.down;
  return (
    <li className="flex flex-col gap-0.5">
      <span className="text-body font-medium text-ink-900">
        {more ? "More" : "Fewer"} {kindName(signal.kind, 2)}
      </span>
      <span className="text-small text-ink-600">
        You {more ? "liked" : "didn't like"} {placeList(places)}.
      </span>
    </li>
  );
}

function Forming({ signal, needed }: { signal: Signal; needed: number }) {
  const disagree = signal.up.length > 0 && signal.down.length > 0;
  const liked = signal.up.length > 0;
  const places = liked ? signal.up : signal.down;
  const left = Math.max(needed - places.length, 1);
  return (
    <li className="flex flex-col gap-0.5">
      <span className="text-body font-medium text-ink-900">{kindName(signal.kind, 2)}</span>
      <span className="text-small text-ink-600">
        {disagree
          ? `Your ratings disagree: you liked ${placeList(signal.up)} but not ${placeList(signal.down)}.`
          : `You ${liked ? "liked" : "didn't like"} ${placeList(places)}. Rate ${left} more ${kindName(signal.kind, left)} the same way and new plans will use it.`}
      </span>
    </li>
  );
}

/** PERS-03: forget what was learned, after asking. Stop ratings are deleted; no undo. */
function ClearLearned() {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const clear = useMutation({
    mutationFn: () => apiFetch<null>("/users/me/signals", { method: "DELETE" }),
    onSuccess: () => {
      setOpen(false);
      void queryClient.invalidateQueries({ queryKey: signalsKey });
      void queryClient.invalidateQueries({ queryKey: ["feedback"] }); // the thumbs on stops
      toast.success("Cleared. New plans won't use your ratings of stops.");
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) clear.reset();
      }}
    >
      <Button variant="secondary" className="self-start" onClick={() => setOpen(true)}>
        Clear what we've learned
      </Button>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Clear what we've learned?</DialogTitle>
          <DialogDescription>
            Your thumbs on stops are deleted, so new plans stop using them. Plans already made don't change, and your
            ratings of whole plans and assistant answers are kept. This can't be undone.
          </DialogDescription>
        </DialogHeader>
        {clear.error != null && (
          <p role="alert" className="text-small text-coral-700">
            {sendError(clear.error)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="secondary">
              Keep it
            </Button>
          </DialogClose>
          <Button variant="danger" onClick={() => clear.mutate()} loading={clear.isPending}>
            Clear
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SignalLists({ data, demo }: { data: SignalsRead; demo: boolean }) {
  if (data.learned.length === 0 && data.forming.length === 0) {
    return (
      <Section title="Nothing yet" description="Rate stops in your plans with a thumbs up or down.">
        <Link to="/dashboard" className="text-small text-primary underline-offset-4 hover:underline">
          Go to your trips
        </Link>
      </Section>
    );
  }
  return (
    <>
      <Section title="Used in new plans">
        {data.learned.length ? (
          <ul className="flex flex-col gap-4">
            {data.learned.map((s) => (
              <Learned key={s.kind} signal={s} />
            ))}
          </ul>
        ) : (
          <p className="text-small text-ink-600">Nothing yet: no kind of place has enough ratings that agree.</p>
        )}
      </Section>
      {data.forming.length > 0 && (
        <Section title="Not learned yet" description="New plans don't use these.">
          <ul className="flex flex-col gap-4">
            {data.forming.map((s) => (
              <Forming key={s.kind} signal={s} needed={data.min_places} />
            ))}
          </ul>
        </Section>
      )}
      {demo ? <p className="text-small text-ink-600">The demo can't change what it has learned.</p> : <ClearLearned />}
    </>
  );
}

/**
 * "What we've learned" (T-308, PERS-03): the kinds of place new plans offer more or
 * less of because of the traveller's ratings, the places behind each, what isn't
 * learned yet, and a way to clear it all (D-16: reviewable and resettable).
 */
export function LearnedPage() {
  const demo = useIsDemo();
  const signals = useQuery({
    queryKey: signalsKey,
    queryFn: ({ signal }) => apiFetch<SignalsRead>("/users/me/signals", { signal }),
  });
  const data = signals.data;

  return (
    <div className="min-h-screen">
      <header className="flex items-center gap-4 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Button variant="ghost" size="sm" asChild>
          <Link to="/dashboard">
            <ArrowLeft aria-hidden="true" />
            Dashboard
          </Link>
        </Button>
        <span className="font-display text-h3 text-ink-900">Travelmet AI</span>
      </header>
      <main id="main" className="outline-none mx-auto flex max-w-3xl flex-col gap-6 px-4 py-8 sm:px-6">
        <div className="flex flex-col gap-2">
          <h1 className="font-display text-h1 text-ink-900">What we've learned</h1>
          <p className="text-body text-ink-600">
            From your thumbs on stops. When {data?.min_places ?? 2} or more places of one kind get the same rating, and
            none of that kind the other, new plans offer that kind a little more, or a little less. Nothing is left out
            of a plan because of it, and plans already made don't change.
          </p>
        </div>
        {signals.status === "pending" ? (
          <p role="status" className="text-small text-ink-600">
            Loading what we've learned…
          </p>
        ) : signals.status === "error" ? (
          <ErrorState
            title="We couldn't load this"
            description="Please try again in a moment."
            requestId={signals.error instanceof ApiError ? signals.error.requestId : null}
          />
        ) : (
          <SignalLists data={signals.data} demo={demo} />
        )}
      </main>
    </div>
  );
}
