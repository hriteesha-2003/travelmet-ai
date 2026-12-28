import { BadgeCheck, ClipboardCheck, ListChecks, Route, Share2, ShieldCheck, Wallet } from "lucide-react";
import type { ReactNode } from "react";

import { useAuth } from "@/features/auth/auth-context";
import { TryDemoButton } from "@/features/demo/TryDemoButton";

import { DestinationCards, PhotoCredit } from "./DestinationCards";
import { HERO } from "./destinations";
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

/** S1's feature strip: what every plan does, each kept by the code (§14, ITIN-11, BUD-02, ITIN-07). */
const FEATURES: { icon: ReactNode; title: string; text: string }[] = [
  {
    icon: <BadgeCheck aria-hidden="true" />,
    title: "Every fact has a source",
    text: "Opening times, prices, routes and weather say where they came from.",
  },
  {
    icon: <ShieldCheck aria-hidden="true" />,
    title: "Checked, not guessed",
    text: "Code checks each day's hours, travel times and budget. Missing data says so.",
  },
  {
    icon: <Wallet aria-hidden="true" />,
    title: "Costs as ranges",
    text: "Low, typical and high, in your currency, at a dated exchange rate.",
  },
  {
    icon: <Share2 aria-hidden="true" />,
    title: "Yours to approve",
    text: "Nothing is final until you approve it. Then share it read-only, or save it as a PDF.",
  },
];

/** S1's top: the full-bleed photo, the headline, the search and the demo. */
function Hero() {
  const { state } = useAuth();
  return (
    <section aria-labelledby="headline" className="relative isolate overflow-hidden bg-ink-900">
      <picture>
        <source media="(max-width: 767px)" srcSet={HERO.portraitSrcSet} sizes="100vw" />
        <img
          src={HERO.src}
          srcSet={HERO.srcSet}
          sizes="100vw"
          alt={HERO.alt}
          fetchPriority="high"
          decoding="async"
          className="absolute inset-0 -z-20 size-full object-cover"
        />
      </picture>
      {/* White text stays readable over any part of the photo (WCAG 1.4.3). */}
      <div
        aria-hidden="true"
        className="absolute inset-0 -z-10 bg-linear-to-b from-ink-900/85 via-ink-900/60 to-ink-900/85 md:bg-linear-to-r md:from-ink-900/90 md:via-ink-900/60 md:to-ink-900/20"
      />
      <div className="mx-auto flex max-w-5xl flex-col gap-8 px-6 pt-16 pb-6 sm:px-10 lg:pt-28">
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
        <PhotoCredit credit={HERO.credit} className="self-end text-white" />
      </div>
    </section>
  );
}

/**
 * S1 Landing (DISC-01, DISC-02, T-132, T-411): the full-bleed photo with the headline
 * and the compact search that hands off to Create Trip, how it works, the feature
 * strip, the launch destinations, "Try the demo" and the footer. The photos are
 * licensed and credited (DATA-11).
 */
export function LandingPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />
      <main id="main" className="outline-none flex-1">
        <Hero />
        <section aria-labelledby="how-it-works" className="mx-auto max-w-5xl px-6 pt-16 sm:px-10">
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
        <section aria-labelledby="features" className="mx-auto max-w-5xl px-6 pt-16 sm:px-10">
          <h2 id="features" className="sr-only">
            What every plan does
          </h2>
          <ul className="grid gap-x-8 gap-y-6 border-y border-line py-8 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((feature) => (
              <li key={feature.title} className="flex gap-3">
                <span className="mt-0.5 shrink-0 text-teal-600 [&_svg]:size-5">{feature.icon}</span>
                <div className="flex flex-col gap-1">
                  <h3 className="text-body font-medium text-ink-900">{feature.title}</h3>
                  <p className="text-small text-ink-600">{feature.text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
        <DestinationCards />
      </main>
      <SiteFooter />
    </div>
  );
}
