import { Link } from "react-router";

import { HealthStatus } from "../features/platform/HealthStatus";

export function HomePage() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-8 p-6">
      <header className="text-center">
        <h1 className="font-display text-display-sm text-ink-900 md:text-display">Travelmet AI</h1>
        <p className="mt-2 text-ink-600">Foundations build (M0): web ↔ API connection check</p>
      </header>
      <HealthStatus />
      <Link to="/styleguide" className="text-small font-medium text-teal-600 hover:underline">
        View the styleguide →
      </Link>
    </main>
  );
}
