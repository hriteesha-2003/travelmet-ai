import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { followJob } from "@/features/planning/follow-job";
import { ApiError, apiFetch } from "@/lib/api/client";
import type { Conversation, JobEvent, Message, MessageAccepted, VersionRead } from "@/lib/api/generated";

export const chatKey = (tripId: string) => ["assistant", tripId] as const;

/** The answer being written now (ASST-02): the text so far, and what it is doing. */
export interface Answering {
  jobId: string;
  text: string;
  /** "Looking at the weather", "Writing the answer": from the job's real events. */
  status: string | null;
}

const blank = (jobId: string): Answering => ({ jobId, text: "", status: null });

/** Folds a job's new events into the answer being written. */
export function answerFrom(answering: Answering, events: JobEvent[]): Answering {
  let { text, status } = answering;
  for (const event of events) {
    if (event.type === "assistant.delta" && typeof event.data.text === "string") text += event.data.text;
    else if (event.type === "node.progress" || event.type === "job.started") status = event.message;
  }
  return { ...answering, text, status };
}

/** What to tell the traveller when a question couldn't be sent (the API's words). */
export function sendError(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

/** The assistant job a 409 `job_active` names, if it is one: follow it instead. */
function answeringJobOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.code !== "job_active") return null;
  const { job_id: jobId, type } = error.details;
  return type === "assistant" && typeof jobId === "string" ? jobId : null;
}

function withMessage(chat: Conversation | undefined, message: Message): Conversation | undefined {
  if (!chat || chat.messages.some((m) => m.id === message.id)) return chat;
  return {
    ...chat,
    messages: [...chat.messages, message],
    updated_at: message.created_at,
  };
}

/**
 * The trip's assistant chat (T-303): its history (`GET …/assistant/messages`),
 * `send(text)` (`POST`, 202 with the job writing the answer), and the answer as it
 * is written, piece by piece from the job's `assistant.delta` events (ASST-02).
 *
 * An answer still being written when the chat opens (a reload, another tab) is
 * followed too: the last question names its job. Each job is followed until it ends,
 * and never again.
 */
export function useAssistant(tripId: string) {
  const queryClient = useQueryClient();
  const chat = useQuery({
    queryKey: chatKey(tripId),
    queryFn: ({ signal }) => apiFetch<Conversation>(`/trips/${tripId}/assistant/messages`, { signal }),
  });
  const [sent, setSent] = useState<string | null>(null); // the job a send started or named
  const [ended, setEnded] = useState<ReadonlySet<string>>(new Set());
  const [answering, setAnswering] = useState<Answering | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The job to follow: the one just sent, or the last question's, until it ends.
  const last = chat.data?.messages.at(-1);
  const waiting = last?.role === "user" && last.job_id ? last.job_id : null;
  const jobId = sent ?? waiting;
  const following = jobId && !ended.has(jobId) ? jobId : null;

  useEffect(() => {
    if (!following) return;
    const controller = new AbortController();
    let reply: Message | null = null;
    const end = () => {
      setEnded((done) => new Set(done).add(following));
      setSent((now) => (now === following ? null : now));
      setAnswering(null);
    };
    followJob(following, {
      signal: controller.signal,
      onEvents: (fresh) => {
        for (const event of fresh) {
          if (event.type === "job.succeeded" && event.data.message) reply = event.data.message as Message;
        }
        setAnswering((now) => answerFrom(now?.jobId === following ? now : blank(following), fresh));
      },
    })
      .then(async (job) => {
        const written = reply;
        if (written) {
          queryClient.setQueryData<Conversation>(chatKey(tripId), (c) => withMessage(c, written));
        } else {
          // Failed: the worker said so in the chat, unless there was no chat to say it in.
          const fresh = await queryClient.fetchQuery({
            queryKey: chatKey(tripId),
            queryFn: () => apiFetch<Conversation>(`/trips/${tripId}/assistant/messages`),
            staleTime: 0,
          });
          const said = fresh.messages.some((m) => m.role === "assistant" && m.job_id === following);
          if (!said && job.error) setError(job.error.message);
        }
        if (!controller.signal.aborted) end();
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        setError(sendError(caught));
        end();
      });
    return () => controller.abort();
  }, [following, queryClient, tripId]);

  const send = useMutation({
    mutationFn: (text: string) =>
      apiFetch<MessageAccepted>(`/trips/${tripId}/assistant/messages`, {
        method: "POST",
        body: JSON.stringify({ text }),
      }),
    onMutate: () => setError(null),
    onSuccess: (accepted) => {
      queryClient.setQueryData<Conversation>(chatKey(tripId), (c) => withMessage(c, accepted.message));
      setSent(accepted.job_id);
    },
    onError: (caught) => {
      const busy = answeringJobOf(caught);
      if (busy) setSent(busy);
      else setError(sendError(caught));
    },
  });

  return {
    messages: chat.data?.messages ?? [],
    loading: chat.isPending,
    loadError: chat.isError ? sendError(chat.error) : null,
    /** The answer being written, from the moment its job is followed. */
    answering: following ? (answering?.jobId === following ? answering : blank(following)) : null,
    error,
    send: send.mutate,
    /** True while a question is on its way or being answered: one at a time per trip. */
    busy: send.isPending || following !== null,
  };
}

/**
 * Apply a proposed change (ASST-04, T-304): a new version of the plan, for review.
 * The chat shows the proposal as applied, and the trip and its versions are read
 * again (the trip now points at the new version).
 */
export function useApplyProposal(tripId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (proposalId: string) =>
      apiFetch<VersionRead>(`/trips/${tripId}/assistant/proposals/${proposalId}/apply`, { method: "POST" }),
    onSuccess: (made, proposalId) => {
      queryClient.setQueryData<Conversation>(chatKey(tripId), (chat) =>
        chat
          ? {
              ...chat,
              messages: chat.messages.map((m) =>
                m.proposal?.id === proposalId
                  ? { ...m, proposal: { ...m.proposal, status: "applied", applied_version_id: made.id } }
                  : m,
              ),
            }
          : chat,
      );
      queryClient.setQueryData(["version", made.id], made);
      void queryClient.invalidateQueries({ queryKey: ["trip", tripId] });
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
    },
  });
}
