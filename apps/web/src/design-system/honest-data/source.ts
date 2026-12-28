import type { SourceRef } from "@/lib/api/generated";

import { fullDate, monthYear } from "@/lib/format";

/** The §14 SourceBadge states. */
export type SourceKind =
  | "sourced"
  | "estimate"
  | "forecast"
  | "typical"
  | "calculated"
  | "user"
  | "ai"
  | "unavailable";

/**
 * Whose figures `user_input` values are: the reader's own, or, on a trip someone
 * shared (S13, T-408), the traveller's who shared it.
 */
export type Owner = "yours" | "theirs";

const ESTIMATE: Record<Owner, string> = { yours: "Your estimate", theirs: "Traveller's estimate" };

/** A source's name as the reader should see it: "Your estimate" is the traveller's on a shared trip. */
export function sourceName(ref: SourceRef, owner: Owner = "yours"): string {
  return owner === "theirs" ? ref.name.replace(/^Your estimate/, ESTIMATE.theirs) : ref.name;
}

export interface SourceLabel {
  kind: SourceKind;
  /** What the badge says: the provider's name, "Estimate · Dec 2026", "Forecast", … */
  text: string;
}

/** Why a value is missing, in words (the API sends a short code). */
const REASONS: Record<string, string> = {
  no_fee_data: "No entry-fee data for this place",
  no_cost_data: "No price data for this destination",
  no_web_price: "No clear price found on the web",
  no_price_data: "No price data for this item",
  no_data: "No data from our sources",
  routing_unavailable: "Routing service unavailable",
};

export function reasonText(reason: string | null | undefined): string {
  return (reason && REASONS[reason]) || "No data from our sources";
}

/**
 * What kind of source a value has (§14 "Honest-data states"). Unavailable wins;
 * then who wrote it (the Planner, the user, our calculation); then how fresh
 * (forecast, typical for these dates); then curated estimates; then the provider.
 */
export function sourceLabel(ref: SourceRef, owner: Owner = "yours"): SourceLabel {
  if (ref.status === "unavailable" || ref.type === "unavailable") return { kind: "unavailable", text: "Unavailable" };
  if (ref.type === "llm_generated" || ref.type === "llm_estimate") return { kind: "ai", text: "AI-written" };
  if (ref.type === "user_input") return { kind: "user", text: ESTIMATE[owner] };
  if (ref.status === "forecast") return { kind: "forecast", text: "Forecast" };
  if (ref.status === "historical") return { kind: "typical", text: "Typical for these dates" };
  if (ref.type === "derived") return { kind: "calculated", text: "Calculated" };
  if ((ref.type === "curated" || ref.type === "cost_index") && ref.status === "estimated") {
    return { kind: "estimate", text: ref.reviewed_at ? `Estimate · ${monthYear(ref.reviewed_at)}` : "Estimate" };
  }
  // ADR 0078: read from web pages, so an estimate however many agree.
  if (ref.type === "web") {
    return { kind: "estimate", text: ref.retrieved_at ? `Web estimate · ${monthYear(ref.retrieved_at)}` : "Web estimate" };
  }
  return { kind: "sourced", text: ref.name };
}

/** The full SourceRef in plain lines, for the badge's tooltip. */
export function sourceDetails(ref: SourceRef, owner: Owner = "yours"): string[] {
  const lines = [`Source: ${sourceName(ref, owner)}`];
  if (ref.status === "unavailable" || ref.type === "unavailable") lines.push(reasonText(ref.reason));
  else if (ref.reason) lines.push(`Note: ${reasonText(ref.reason)}`);
  if (ref.reviewed_at) lines.push(`Reviewed ${fullDate(ref.reviewed_at)}`);
  if (ref.retrieved_at) lines.push(`Retrieved ${fullDate(ref.retrieved_at)}`);
  if (ref.confidence) lines.push(`Confidence: ${ref.confidence}`);
  if (ref.licence) lines.push(`Licence: ${ref.licence}`);
  if (ref.attribution) lines.push(ref.attribution);
  return lines;
}

/** A straight-line estimate when routing had no answer (MAP-06). */
export const isApproximate = (ref: SourceRef) => ref.type === "derived" && ref.confidence === "low";
