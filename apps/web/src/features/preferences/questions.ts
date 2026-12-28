// The preference questions (S3, S11): their wording, their order in onboarding, and
// each saved answer in words.
import { LIMITS } from "@/features/trips/rules";
import { INTEREST_LABEL, PACE_LABEL, STAY_LABEL, STYLE_LABEL, TRANSPORT_LABEL } from "@/features/trips/trip-form";
import type { Preferences } from "@/lib/api/generated";

import { ACCESS_LABEL, BAND_LABEL, type PreferenceField } from "./preferences";

// PREF-01's questions, in its order. Access needs are on the profile (S11), not here.
export const STEPS: PreferenceField[] = ["styles", "interests", "budget_band", "stay_tier", "transport", "pace"];

/** Each question, as onboarding asks it (S3) and the profile shows it (S11). */
export const QUESTIONS: Record<PreferenceField, { title: string; label: string; hint?: string }> = {
  styles: {
    title: "What kind of trips do you enjoy?",
    label: "Travel styles",
    hint: "Pick any. A new trip starts with the first one.",
  },
  interests: {
    title: "What do you like to see and do?",
    label: "Interests",
    hint: `Pick up to ${LIMITS.maxInterests}.`,
  },
  budget_band: {
    title: "How much room do you like in your budget?",
    label: "Budget",
    hint: "Compared with the cheapest plan at your stay level. Where we have prices, a new trip suggests an amount.",
  },
  stay_tier: { title: "Where do you like to stay?", label: "Stay" },
  transport: { title: "How do you like to get around?", label: "Getting around" },
  pace: { title: "How full should your days be?", label: "Pace" },
  access_flags: {
    title: "Anything we should plan around?",
    label: "Access needs",
    hint: "Optional. Saved as these choices only, never as free text.",
  },
};

/** A saved answer in words, for the review step and the profile. */
export function answerText(field: PreferenceField, value: Required<Preferences>): string {
  const none = "No preference";
  switch (field) {
    case "styles":
      return value.styles.map((s) => STYLE_LABEL[s]).join(", ") || none;
    case "interests":
      return value.interests.map((i) => INTEREST_LABEL[i]).join(", ") || none;
    case "access_flags":
      return value.access_flags.map((a) => ACCESS_LABEL[a]).join(", ") || "None";
    case "budget_band":
      return value.budget_band ? BAND_LABEL[value.budget_band].title : none;
    case "stay_tier":
      return value.stay_tier ? STAY_LABEL[value.stay_tier].title : none;
    case "pace":
      return value.pace ? PACE_LABEL[value.pace].title : none;
    case "transport":
      return value.transport ? TRANSPORT_LABEL[value.transport] : none;
  }
}
