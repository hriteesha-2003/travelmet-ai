import { describe, expect, it } from "vitest";

import type { LlmSummary } from "@/lib/api/generated";

import { callsLine } from "./llm-calls";

const summary = (over: Partial<LlmSummary> = {}): LlmSummary => ({
  calls: 2,
  answered: 2,
  outcomes: { ok: 2 },
  input_tokens: 2400,
  output_tokens: 750,
  calls_without_tokens: 0,
  latency_ms: 28_000,
  latency_p50_ms: 7_000,
  latency_p95_ms: 21_000,
  ...over,
});

describe("callsLine (T-403, PLAT-04)", () => {
  it("counts calls and tokens and sums the time", () => {
    expect(callsLine(summary())).toBe("2 calls · 2,400 tokens in, 750 out · 28.0 s");
    expect(callsLine(summary({ calls: 1, latency_ms: 850 }))).toBe("1 call · 2,400 tokens in, 750 out · 0.9 s");
  });

  it("says tokens weren't reported instead of showing zero", () => {
    expect(callsLine(summary({ input_tokens: 0, output_tokens: 0, calls_without_tokens: 2 }))).toBe(
      "2 calls · tokens not reported · 28.0 s",
    );
  });
});
