import { LogOut, Map } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { useAuth } from "@/features/auth/auth-context";
import { DestinationCombobox } from "@/features/destinations/DestinationCombobox";
import { DestinationPreview } from "@/features/destinations/DestinationPreview";
import type { DestinationSuggestion } from "@/lib/api/generated";
import { Button } from "@/design-system/primitives/button";
import { EmptyState } from "@/design-system/primitives/states";

/**
 * Placeholder for S4 so sign-in has somewhere to land. T-111 replaces the body with
 * the real trip list once trips exist (T-109).
 */
export function DashboardPage() {
  const { state, signOut } = useAuth();
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  const [destination, setDestination] = useState<DestinationSuggestion | null>(null);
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
        <p className="mt-2 text-ink-600">You're signed in.</p>
        <section className="mt-8 flex flex-col gap-4" aria-labelledby="where-to">
          <h2 id="where-to" className="font-display text-h3 text-ink-900">
            Where to next?
          </h2>
          <DestinationCombobox value={destination} onChange={setDestination} />
          {destination && <DestinationPreview place={destination} />}
        </section>
        <EmptyState
          className="mt-8"
          icon={<Map aria-hidden="true" />}
          title="No trips yet"
          description="Trip planning arrives in the next tasks of this milestone. Your trips will appear here."
        />
      </main>
    </div>
  );
}
