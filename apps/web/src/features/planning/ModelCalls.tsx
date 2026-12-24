import type { LlmCallRead } from "@/lib/api/generated";
import { count, seconds } from "@/lib/format";

import { callsLine, useLlmCalls } from "./llm-calls";

/** Each recorded outcome (app/llm/calls.py) in plain words; an unknown one shows as recorded. */
const OUTCOMES: Record<string, string> = {
  ok: "Valid answer",
  invalid_output: "Didn't fit the plan's format",
  truncated: "Cut off at the token limit",
  llm_timeout: "Timed out",
  llm_unavailable: "Model unavailable",
  llm_rate_limited: "Rate limited",
  llm_bad_request: "Request refused",
  llm_bad_response: "Unreadable reply",
  llm_invalid_output: "Didn't fit the plan's format",
  internal_error: "Error",
};

const step = (call: LlmCallRead) => `Attempt ${call.attempt}, ${call.kind === "repair" ? "repair" : "answer"}`;
const tokens = (value: number | null | undefined) => (value == null ? "not reported" : count(value));

/**
 * A finished job's model calls (PLAT-04, T-403): how many, how long and how many tokens,
 * as recorded per call. Collapsed under the outcome: it is a detail, not the plan.
 */
export function ModelCalls({ jobId }: { jobId: string }) {
  const calls = useLlmCalls(jobId);
  if (calls.isPending) return null;
  if (calls.isError) return <p className="mt-6 text-small text-ink-600">Model call details aren't available right now.</p>;
  const { summary, calls: list } = calls.data;
  if (list.length === 0) return <p className="mt-6 text-small text-ink-600">No model calls are on record for this plan.</p>;
  const models = [...new Set(list.map((c) => `${c.model} (${c.provider})`))].join(", ");
  const partial = summary.calls_without_tokens > 0 && summary.calls_without_tokens < summary.calls;
  return (
    <details className="mt-6 rounded-card border border-line bg-surface p-4">
      <summary className="cursor-pointer text-small text-ink-900">Model calls: {callsLine(summary)}</summary>
      <p className="mt-3 text-small text-ink-600">Model: {models}</p>
      {/* Its own scroller: on a narrow phone the table may scroll, the page never does
          (T-407). Focusable, so the keyboard can scroll it too. */}
      <div role="region" aria-label="Calls" tabIndex={0} className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-small">
          <caption className="sr-only">Each call to the planner's model</caption>
          <thead className="text-ink-600">
            <tr>
              <th scope="col" className="py-1 pr-3 font-medium">Call</th>
              <th scope="col" className="py-1 pr-3 font-medium">Result</th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">Tokens in</th>
              <th scope="col" className="py-1 pr-3 text-right font-medium">Tokens out</th>
              <th scope="col" className="py-1 text-right font-medium">Time</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line text-ink-900">
            {list.map((c, n) => (
              <tr key={n}>
                <td className="py-1 pr-3">{step(c)}</td>
                <td className="py-1 pr-3">{OUTCOMES[c.outcome] ?? c.outcome}</td>
                <td className="py-1 pr-3 text-right whitespace-nowrap tabular-nums">{tokens(c.input_tokens)}</td>
                <td className="py-1 pr-3 text-right whitespace-nowrap tabular-nums">{tokens(c.output_tokens)}</td>
                <td className="py-1 text-right whitespace-nowrap tabular-nums">{seconds(c.latency_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {partial && (
        <p className="mt-3 text-small text-ink-600">
          {summary.calls_without_tokens} of {summary.calls} calls had no token count from the provider; the token
          totals leave them out.
        </p>
      )}
    </details>
  );
}
