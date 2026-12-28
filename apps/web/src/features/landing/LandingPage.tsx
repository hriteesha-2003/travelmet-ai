import { BadgeCheck, ClipboardCheck, ListChecks, Route, Share2, ShieldCheck, Sparkles, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Reveal } from "@/design-system/motion/Reveal";
import { Button } from "@/design-system/primitives/button";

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
const FEATURES: { icon: ReactNode; title: string; text: string; tile: string }[] = [
  {
    tile: "bg-tile-grape",
    icon: <BadgeCheck aria-hidden="true" />,
    title: "Every fact has a source",
    text: "Opening times, prices, routes and weather say where they came from.",
  },
  {
    tile: "bg-tile-ocean",
    icon: <ShieldCheck aria-hidden="true" />,
    title: "Checked, not guessed",
    text: "Code checks each day's hours, travel times and budget. Missing data says so.",
  },
  {
    tile: "bg-tile-forest",
    icon: <Wallet aria-hidden="true" />,
    title: "Costs as ranges",
    text: "Low, typical and high, in your currency, at a dated exchange rate.",
  },
  {
    tile: "bg-tile-sunset",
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
      {/* The gradient at 90% keeps white text 5:1 or more over any part of the photo
          (WCAG 1.4.3; tokens.test.ts). */}
      <div aria-hidden="true" className="absolute inset-0 -z-10 bg-hero-gradient opacity-90" />
      <div className="mx-auto flex max-w-6xl flex-col gap-8 px-6 pt-16 pb-8 sm:px-10 lg:pt-24">
        <div className="max-w-3xl">
          <p className="glass-dark inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-small font-medium text-white">
            <Sparkles aria-hidden="true" className="size-4" />
            AI trip planner · every fact sourced
          </p>
          <h1 id="headline" className="mt-5 font-display text-display-sm text-white md:text-[4.25rem] md:leading-[1.02]">
            Your next journey, <span className="text-gradient-light">intelligently planned.</span>
          </h1>
          <p className="mt-5 max-w-2xl text-lg text-white">
            Day-by-day plans you can check: every opening time, price and route shows where it came from.
          </p>
        </div>
        <div className="rounded-sheet glass-dark p-2 shadow-lg">
          <TripSearch />
        </div>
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

/** The closing band: sign up, or look at the demo first. */
function ClosingCall() {
  const { state } = useAuth();
  if (state.status !== "anonymous") return null;
  return (
    <section aria-labelledby="closing" className="mx-auto max-w-6xl px-6 pb-20 sm:px-10">
      <Reveal className="relative isolate overflow-hidden rounded-sheet bg-ink-900 bg-hero-gradient px-6 py-14 text-center shadow-lg sm:px-12">
        <h2 id="closing" className="font-display text-h1 text-white md:text-[2.75rem] md:leading-tight">
          Ready for a plan you can <span className="text-gradient-light">trust?</span>
        </h2>
        <p className="mx-auto mt-4 max-w-xl text-white">
          Tell us where and when. Travelmet does the research, and shows you every source. Or try the demo at the
          top of the page first.
        </p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Button asChild size="lg" variant="secondary">
            <Link to="/register">Create a free account</Link>
          </Button>
          <Link
            to="/login"
            className="rounded-full px-4 py-2 font-semibold text-white underline-offset-4 hover:underline"
          >
            I have an account: log in
          </Link>
        </div>
      </Reveal>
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
        <section aria-labelledby="how-it-works" className="mx-auto max-w-6xl px-6 pt-20 sm:px-10">
          <p className="text-caption font-semibold tracking-widest text-brand-600 uppercase">Three steps</p>
          <h2 id="how-it-works" className="mt-2 font-display text-h1 text-ink-900 md:text-[2.75rem] md:leading-tight">
            How it <span className="text-gradient">works</span>
          </h2>
          <ol className="mt-10 grid gap-6 md:grid-cols-3">
            {STEPS.map((step, i) => (
              <li key={step.title}>
                <Reveal
                  delay={i * 0.08}
                  className="lift relative flex h-full flex-col gap-3 overflow-hidden rounded-card border border-line bg-surface p-7 shadow-sm"
                >
                <span
                  aria-hidden="true"
                  className="absolute -top-4 right-4 font-display text-[6rem] leading-none text-brand-600 opacity-[0.07]"
                >
                  {i + 1}
                </span>
                <span className="flex size-12 items-center justify-center rounded-2xl bg-brand-gradient text-white shadow-glow [&_svg]:size-6">
                  {step.icon}
                </span>
                <h3 className="mt-2 text-h3 text-ink-900">
                  <span className="sr-only">Step {i + 1}: </span>
                  {step.title}
                </h3>
                <p className="text-ink-600">{step.text}</p>
                </Reveal>
              </li>
            ))}
          </ol>
        </section>
        <section aria-labelledby="features" className="mx-auto max-w-6xl px-6 pt-20 sm:px-10">
          <h2 id="features" className="sr-only">
            What every plan does
          </h2>
          <ul className="grid gap-5 rounded-sheet bg-soft-gradient p-6 sm:grid-cols-2 sm:p-8 lg:grid-cols-4">
            {FEATURES.map((feature, i) => (
              <li key={feature.title}>
                <Reveal delay={i * 0.06} className="lift flex h-full flex-col gap-3 rounded-card bg-surface p-5 shadow-sm">
                <span
                  className={`flex size-11 items-center justify-center rounded-xl text-white shadow-md [&_svg]:size-5 ${feature.tile}`}
                >
                  {feature.icon}
                </span>
                <h3 className="text-body font-semibold text-ink-900">{feature.title}</h3>
                <p className="text-small text-ink-600">{feature.text}</p>
                </Reveal>
              </li>
            ))}
          </ul>
        </section>
        <DestinationCards />
        <ClosingCall />
      </main>
      <SiteFooter />
    </div>
  );
}
