import { ClipboardCheck, ListChecks, Route } from "lucide-react";
import type { ReactNode } from "react";

import { useAuth } from "@/features/auth/auth-context";
import { TryDemoButton } from "@/features/demo/TryDemoButton";

import { SiteFooter, SiteHeader } from "./SiteChrome";
import { TripSearch } from "./TripSearch";

const STEPS: { icon: ReactNode; title: string; text: string }[] = [
  {
    icon: <ListChecks aria-hidden="true" />,
    title: "Tell us about the trip",
    text: "Where, when, who's going, your budget and what you enjoy. Trips of 1 to 7 days.",
  },
  {
    icon: <Route aria-hidden="true" />,
    title: "Travelmet plans it",
    text: "It finds places, routes, weather and prices, and an AI planner arranges the days. Each day is then checked against opening hours, travel times and your budget.",
  },
  {
    icon: <ClipboardCheck aria-hidden="true" />,
    title: "Check it and approve",
    text: "Every opening time, price and route shows where it came from, and anything we couldn't find says so. Approve the plan, or reject it.",
  },
];

/**
 * S1 Landing, the P0 minimal version (DISC-01, T-132): headline, compact search that
 * hands off to Create Trip, how it works, "Try the demo", and the footer. The
 * full-bleed photo and destination grid come with licensed images (DATA-11, T-411),
 * so the hero uses the design tokens only, like the sign-in panel.
 */
export function LandingPage() {
  const { state } = useAuth();
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />
      <main id="main" className="outline-none flex-1">
        <section aria-labelledby="headline" className="relative overflow-hidden bg-teal-600 px-6 py-16 sm:px-10 lg:py-24">
          <div aria-hidden="true" className="absolute -top-24 -right-24 size-96 rounded-full bg-teal-50/10" />
          <div aria-hidden="true" className="absolute bottom-0 -left-16 size-64 rounded-full bg-sand-200/10" />
          <div className="relative mx-auto flex max-w-5xl flex-col gap-8">
            <div className="max-w-2xl">
              <h1 id="headline" className="font-display text-display-sm text-white md:text-display">
                Your next journey, intelligently planned.
              </h1>
              <p className="mt-4 text-white">
                Day-by-day plans you can check: every opening time, price and route shows where it came from.
              </p>
            </div>
            <TripSearch />
            {state.status === "anonymous" && (
              <div className="flex flex-wrap items-center gap-3 text-white">
                <span>Just looking?</span>
                <TryDemoButton />
                <span className="text-small">No sign-up: open trips the planner already made.</span>
              </div>
            )}
          </div>
        </section>
        <section aria-labelledby="how-it-works" className="mx-auto max-w-5xl px-6 py-16 sm:px-10">
          <h2 id="how-it-works" className="font-display text-h2 text-ink-900">
            How it works
          </h2>
          <ol className="mt-8 grid gap-6 md:grid-cols-3">
            {STEPS.map((step, i) => (
              <li key={step.title} className="flex flex-col gap-3 rounded-card border border-line bg-surface p-6 shadow-sm">
                <span className="flex size-10 items-center justify-center rounded-full bg-sand-200 text-ink-900">
                  {step.icon}
                </span>
                <h3 className="text-h3 text-ink-900">
                  <span className="sr-only">Step {i + 1}: </span>
                  {step.title}
                </h3>
                <p className="text-ink-600">{step.text}</p>
              </li>
            ))}
          </ol>
        </section>
      </main>
      <SiteFooter />
    </div>
  );
}
