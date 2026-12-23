import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { useAuth } from "@/features/auth/auth-context";
import { TryDemoButton } from "@/features/demo/TryDemoButton";

import { HealthStatus } from "../features/platform/HealthStatus";

// Temporary home until the landing page (S1, T-132).
export function HomePage() {
  const { state } = useAuth();

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-8 p-6">
      <header className="text-center">
        <h1 className="font-display text-display-sm text-ink-900 md:text-display">Travelmet AI</h1>
        <p className="mt-2 text-ink-600">Development build (M1): accounts are live</p>
      </header>
      <nav aria-label="Account" className="flex gap-3">
        {state.status === "authenticated" ? (
          <Button asChild>
            <Link to="/dashboard">Go to your dashboard</Link>
          </Button>
        ) : (
          <>
            <Button asChild>
              <Link to="/register">Sign up</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link to="/login">Log in</Link>
            </Button>
            <TryDemoButton />
          </>
        )}
      </nav>
      <HealthStatus />
      <Link to="/styleguide" className="text-small font-medium text-teal-600 hover:underline">
        View the styleguide →
      </Link>
    </main>
  );
}
