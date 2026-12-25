import { ArrowRight, Check, MessageCircle, SendHorizontal } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent, type KeyboardEvent } from "react";
import { Link } from "react-router";

import { SourcePill } from "@/design-system/honest-data/SourceBadge";
import { Button, buttonVariants } from "@/design-system/primitives/button";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@/design-system/primitives/drawer";
import { Textarea } from "@/design-system/primitives/textarea";
import { FeedbackThumbs } from "@/features/feedback/FeedbackThumbs";
import { useVersion } from "@/features/itinerary/useVersion";
import { tripDates } from "@/features/trips/trip-format";
import type { Message, Proposal, Trip, VersionRead } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { SIDE, suggestions } from "./suggestions";
import { sendError, useApplyProposal, useAssistant, type Answering } from "./useAssistant";

const MAX_QUESTION = 1000;

function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", onChange);
      return () => media.removeEventListener("change", onChange);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

/** The trip and the plan the assistant answers from (S10's context chip); `undefined` while it loads. */
function ContextChip({ trip, version }: { trip: Trip; version: VersionRead | null | undefined }) {
  const review = version?.status === "proposed" || version?.status === "needs_review";
  const plan =
    version === undefined ? null : version ? `plan v${version.version}${review ? ", in review" : ""}` : "no plan yet";
  return (
    <p className="inline-flex w-fit max-w-full flex-wrap items-center gap-x-1.5 rounded-full border border-line bg-paper px-3 py-1 text-caption text-ink-900">
      <span className="font-medium">{trip.destination.name}</span>
      <span aria-hidden="true">·</span>
      <span className="tabular">{tripDates(trip)}</span>
      {plan && (
        <>
          <span aria-hidden="true">·</span>
          <span>{plan}</span>
        </>
      )}
    </p>
  );
}

/** DiffCard (§14): the change, worked out in code; nothing changes until Apply. */
function DiffCard({ tripId, proposal, demo }: { tripId: string; proposal: Proposal; demo: boolean }) {
  const apply = useApplyProposal(tripId);
  const applied = proposal.status === "applied";
  return (
    <section
      aria-label="Suggested change"
      className="mt-3 flex flex-col gap-3 rounded-card border border-line bg-paper p-3"
    >
      <h3 className="text-small font-medium text-ink-900">{applied ? "Change applied" : "Suggested change"}</h3>
      <ul className="flex flex-col gap-1.5 text-small text-ink-900">
        {proposal.changes.map((change) => (
          <li key={`${change.activity_id}-${change.action}`} className="flex gap-2">
            <span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-ink-600" />
            <span className="min-w-0 break-words">{change.summary}</span>
          </li>
        ))}
      </ul>
      {proposal.typical_before && proposal.typical_after && proposal.typical_before !== proposal.typical_after && (
        <p className="flex flex-wrap items-center gap-x-1.5 text-small text-ink-600">
          Typical cost
          <span className="tabular text-ink-900">{proposal.typical_before}</span>
          <ArrowRight aria-label="becomes" className="size-3.5" />
          <span className="tabular text-ink-900">{proposal.typical_after}</span>
          <SourcePill kind="calculated" text="Calculated" />
        </p>
      )}
      {applied ? (
        <p className="flex flex-wrap items-center gap-2 text-small text-ink-900">
          <Check aria-hidden="true" className="size-4 text-moss-600" />
          It's a new version of the plan, waiting for your review.
          <Link to={`/trips/${tripId}/review`} className={buttonVariants({ variant: "link", size: "sm" })}>
            Review it
          </Link>
        </p>
      ) : demo ? (
        <p className="text-small text-ink-600">The demo can't change plans.</p>
      ) : (
        <div className="flex flex-col gap-2">
          <p className="text-caption text-ink-600">
            Nothing changes until you press Apply. It makes a new version to review.
          </p>
          <Button size="sm" className="w-fit" disabled={apply.isPending} onClick={() => apply.mutate(proposal.id)}>
            {apply.isPending ? "Applying…" : "Apply"}
          </Button>
          {apply.error && (
            <p role="alert" className="text-small text-destructive">
              {sendError(apply.error)}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function Said({ message, tripId, demo }: { message: Message; tripId: string; demo: boolean }) {
  if (message.role === "user") {
    return (
      <li className="ml-8 self-end rounded-card rounded-br-sm bg-ink-900 px-3 py-2 text-small text-paper">
        <span className="sr-only">You: </span>
        <span className="whitespace-pre-line break-words">{message.text}</span>
      </li>
    );
  }
  const notices = message.notices ?? [];
  return (
    <li className="mr-4 flex flex-col gap-2 rounded-card rounded-bl-sm border border-line bg-surface px-3 py-2 text-small text-ink-900">
      <span className="sr-only">Assistant: </span>
      {message.failed ? (
        <p className="text-ink-600">{message.text}</p>
      ) : (
        <>
          <p className="whitespace-pre-line break-words">{message.text}</p>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <SourcePill kind="ai" text="AI-written" />
            {!demo && (
              <FeedbackThumbs
                tripId={tripId}
                target={{ type: "assistant_reply", id: message.id, trip_id: tripId }}
                subject="this answer"
                className="items-end"
              />
            )}
          </div>
        </>
      )}
      {notices.length > 0 && (
        <ul aria-label="Unavailable" className="flex flex-col gap-1">
          {notices.map((notice) => (
            <li key={notice} className="flex flex-wrap items-center gap-1.5 text-caption text-ink-600">
              <SourcePill kind="unavailable" text="Unavailable" />
              <span className="min-w-0 break-words">{notice}</span>
            </li>
          ))}
        </ul>
      )}
      {message.proposal && <DiffCard tripId={tripId} proposal={message.proposal} demo={demo} />}
    </li>
  );
}

/** The answer being written (ASST-02): what it is doing, from real events, and the text so far. */
function Writing({ answering }: { answering: Answering }) {
  return (
    <li
      aria-busy="true"
      className="mr-4 flex flex-col gap-1 rounded-card rounded-bl-sm border border-line bg-surface px-3 py-2 text-small text-ink-900"
    >
      <span className="text-caption text-ink-600">{answering.status ?? "Waiting for the assistant"}…</span>
      {answering.text && <p className="whitespace-pre-line break-words">{answering.text}</p>}
    </li>
  );
}

/** S10's body: the chat, suggested prompts while it's empty, and the question box. */
export function AssistantChat({
  trip,
  version,
  demo,
}: {
  trip: Trip;
  /** `undefined` while the plan loads: no suggestions until it is known. */
  version: VersionRead | null | undefined;
  demo: boolean;
}) {
  const { messages, loading, loadError, answering, error, send, busy } = useAssistant(trip.id);
  const [text, setText] = useState("");
  const end = useRef<HTMLLIElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length, answering?.text]);

  const ask = (question: string) => {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    send(trimmed);
    setText("");
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    ask(text);
  };
  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      ask(text);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {loading ? (
          <p role="status" className="text-small text-ink-600">
            Loading the conversation…
          </p>
        ) : loadError ? (
          <p role="alert" className="text-small text-destructive">
            {loadError}
          </p>
        ) : (
          <ol aria-label="Conversation" aria-live="polite" className="flex flex-col gap-3">
            {messages.length === 0 && !answering && (
              <li className="text-small text-ink-600">
                Ask about this trip: the plan, the weather, the budget or places nearby. It can also suggest changes to
                the plan.
              </li>
            )}
            {messages.map((message) => (
              <Said key={message.id} message={message} tripId={trip.id} demo={demo} />
            ))}
            {answering && <Writing answering={answering} />}
            <li ref={end} aria-hidden="true" />
          </ol>
        )}
      </div>
      <div className="flex flex-col gap-3 border-t border-line px-4 py-3">
        {error && (
          <p role="alert" className="text-small text-destructive">
            {error}
          </p>
        )}
        {demo ? (
          <p className="text-small text-ink-600">The demo can't ask the assistant. Create an account to try it.</p>
        ) : (
          <>
            {messages.length === 0 && !busy && version !== undefined && (
              <ul aria-label="Suggested questions" className="flex flex-wrap gap-2">
                {suggestions(trip, version).map((prompt) => (
                  <li key={prompt}>
                    <button
                      type="button"
                      onClick={() => ask(prompt)}
                      className="min-h-11 rounded-full border border-line bg-surface px-3 py-1.5 text-left text-small text-ink-900 hover:bg-accent sm:min-h-9"
                    >
                      {prompt}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <form onSubmit={submit} className="flex items-end gap-2">
              <label htmlFor="assistant-question" className="sr-only">
                Your question
              </label>
              <Textarea
                id="assistant-question"
                value={text}
                maxLength={MAX_QUESTION}
                rows={2}
                placeholder="Ask about this trip"
                onChange={(event) => setText(event.target.value)}
                onKeyDown={onKey}
                className="max-h-40 min-h-11 flex-1 resize-none bg-surface"
              />
              <Button type="submit" size="icon" disabled={busy || !text.trim()} aria-label="Send">
                <SendHorizontal aria-hidden="true" />
              </Button>
            </form>
            {text.length > MAX_QUESTION - 100 && (
              <p className="text-caption text-ink-600 tabular">
                {text.length} of {MAX_QUESTION} characters
              </p>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/**
 * S10 Assistant (T-305, ASST-01): a slide-over from the right from tablet up, a full
 * sheet from the bottom on a phone. The chat is loaded when it is opened.
 */
export function AssistantPanel({ trip, demo }: { trip: Trip; demo: boolean }) {
  const [open, setOpen] = useState(false);
  const side = useMedia(SIDE);
  const version = useVersion(open ? trip.current_version_id : null);
  const current = trip.current_version_id ? version.data : null;
  return (
    <Drawer open={open} onOpenChange={setOpen} direction={side ? "right" : "bottom"}>
      <DrawerTrigger asChild>
        <Button variant="ghost" size="sm">
          <MessageCircle aria-hidden="true" />
          Ask the assistant
        </Button>
      </DrawerTrigger>
      <DrawerContent
        className={cn(
          "data-[vaul-drawer-direction=right]:w-full data-[vaul-drawer-direction=right]:sm:max-w-md",
          "data-[vaul-drawer-direction=bottom]:mt-0 data-[vaul-drawer-direction=bottom]:h-[94dvh] data-[vaul-drawer-direction=bottom]:max-h-[94dvh]",
        )}
      >
        <DrawerHeader className="gap-2 border-b border-line text-left group-data-[vaul-drawer-direction=bottom]/drawer-content:text-left">
          <DrawerTitle className="font-display text-h2 text-ink-900">Trip assistant</DrawerTitle>
          <DrawerDescription className="text-small text-ink-600">
            Answers from this trip, its plan and your saved preferences, and says when something is unavailable.
          </DrawerDescription>
          <ContextChip trip={trip} version={current} />
        </DrawerHeader>
        {open && <AssistantChat trip={trip} version={current} demo={demo} />}
      </DrawerContent>
    </Drawer>
  );
}
