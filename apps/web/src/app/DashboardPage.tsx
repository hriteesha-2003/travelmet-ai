import { Eye, LogOut, Plus, Sparkles, UserRound } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { useAuth, useIsDemo } from "@/features/auth/auth-context";
import { Logo } from "@/design-system/brand/Logo";
import { Button } from "@/design-system/primitives/button";
import { TripList } from "@/features/trips/TripList";

// The welcome band (ADR 0071): white text on the hero gradient, 5:1 or more everywhere.
const CARD =
  "relative isolate mt-8 flex flex-col items-start gap-5 overflow-hidden rounded-sheet bg-ink-900 bg-hero-gradient p-7 shadow-lg sm:flex-row sm:items-center sm:justify-between sm:p-9";

function PlanNew() {
  return (
    <section aria-labelledby="plan-new" className={CARD}>
      <div aria-hidden="true" className="absolute -top-16 -right-10 -z-10 size-64 rounded-full bg-brand-50/10" />
      <div>
        <p className="glass-dark inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-caption font-semibold text-white">
          <Sparkles aria-hidden="true" className="size-3.5" />
          AI planner
        </p>
        <h2 id="plan-new" className="mt-3 font-display text-h1 text-white">
          Plan a new trip
        </h2>
        <p className="mt-1 text-white">Pick a place, dates and what you enjoy. 1 to 7 days.</p>
      </div>
      <Button asChild size="lg" variant="secondary">
        <Link to="/trips/new">
          <Plus aria-hidden="true" />
          Plan a trip
        </Link>
      </Button>
    </section>
  );
}

/** In the demo (T-131), in place of "Plan a new trip": what these trips are. The banner above has the way out. */
function DemoIntro() {
  return (
    <section aria-labelledby="demo-intro" className={CARD}>
      <div>
        <h2 id="demo-intro" className="flex items-center gap-2 font-display text-h1 text-white">
          <Eye aria-hidden="true" className="size-6" />
          Explore the demo trips
        </h2>
        <p className="mt-1 text-white">
          Open a trip to see its days, map and budget, and where each fact came from.
        </p>
      </div>
    </section>
  );
}

/** S4 Dashboard: greeting, "Plan a new trip" card, and the trip list (T-111). */
export function DashboardPage() {
  const { state, signOut } = useAuth();
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  const name = state.status === "authenticated" ? state.user.name : "";
  const demo = useIsDemo();

  async function onSignOut() {
    setLeaving(true);
    try {
      await signOut();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  return (
    <div className="min-h-screen">
      <header className="glass sticky top-0 z-40 flex items-center justify-between border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Link to="/" aria-label="Travelmet AI, home" className="rounded-xl">
          <Logo />
        </Link>
        <div className="flex items-center gap-1">
          {!demo && (
            <Button variant="ghost" size="sm" asChild>
              <Link to="/profile">
                <UserRound aria-hidden="true" />
                Profile
              </Link>
            </Button>
          )}
          <Button variant="ghost" size="sm" loading={leaving} onClick={onSignOut}>
            {!leaving && <LogOut aria-hidden="true" />}
            {demo ? "Leave the demo" : "Log out"}
          </Button>
        </div>
      </header>
      <main id="main" className="outline-none mx-auto max-w-5xl px-6 py-10">
        <p className="text-caption font-semibold tracking-widest text-brand-600 uppercase">Your dashboard</p>
        <h1 className="mt-1 font-display text-h1 text-ink-900 md:text-[2.75rem] md:leading-tight">
          Hello, <span className="text-gradient">{name}</span>
        </h1>
        {demo ? <DemoIntro /> : <PlanNew />}
        <section aria-labelledby="your-trips" className="mt-10 flex flex-col gap-4">
          <h2 id="your-trips" className="font-display text-h2 text-ink-900">
            {demo ? "Demo trips" : "Your trips"}
          </h2>
          <TripList />
        </section>
      </main>
    </div>
  );
}
