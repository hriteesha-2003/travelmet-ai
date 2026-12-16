import { LogOut, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { useAuth } from "@/features/auth/auth-context";
import { Button } from "@/design-system/primitives/button";
import { TripList } from "@/features/trips/TripList";

/** S4 Dashboard: greeting, "Plan a new trip" card, and the trip list (T-111). */
export function DashboardPage() {
  const { state, signOut } = useAuth();
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  const name = state.status === "authenticated" ? state.user.name : "";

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
      <header className="flex items-center justify-between border-b border-line bg-surface px-6 py-4">
        <span className="font-display text-h3 text-ink-900">Travelmet AI</span>
        <Button variant="ghost" size="sm" loading={leaving} onClick={onSignOut}>
          {!leaving && <LogOut aria-hidden="true" />}
          Log out
        </Button>
      </header>
      <main className="mx-auto max-w-3xl px-6 py-10">
        <h1 className="font-display text-h1 text-ink-900">Hello, {name}</h1>
        <section
          aria-labelledby="plan-new"
          className="mt-8 flex flex-col items-start gap-4 rounded-card border border-line bg-surface p-6 shadow-sm sm:flex-row sm:items-center sm:justify-between"
        >
          <div>
            <h2 id="plan-new" className="font-display text-h3 text-ink-900">
              Plan a new trip
            </h2>
            <p className="mt-1 text-ink-600">Pick a place, dates and what you enjoy. 1 to 7 days.</p>
          </div>
          <Button asChild size="lg">
            <Link to="/trips/new">
              <Plus aria-hidden="true" />
              Plan a trip
            </Link>
          </Button>
        </section>
        <section aria-labelledby="your-trips" className="mt-10 flex flex-col gap-4">
          <h2 id="your-trips" className="font-display text-h2 text-ink-900">
            Your trips
          </h2>
          <TripList />
        </section>
      </main>
    </div>
  );
}
