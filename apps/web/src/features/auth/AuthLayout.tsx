import type { ReactNode } from "react";
import { Link } from "react-router";

/**
 * S2 layout: form on the left, a brand panel on the right (large screens only).
 *
 * The spec's rotating destination photos need licensed images with credits
 * (DATA-11, Wikimedia Commons, M3). Until then the panel uses design tokens only,
 * rather than photos we have no licence for.
 */
export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <main id="main" className="outline-none flex flex-col px-6 py-8 sm:px-10">
        <Link to="/" className="font-display text-h3 text-ink-900">
          Travelmet AI
        </Link>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">
          <h1 className="font-display text-h1 text-ink-900">{title}</h1>
          <p className="mt-2 text-ink-600">{subtitle}</p>
          <div className="mt-8">{children}</div>
        </div>
      </main>
      <aside
        aria-hidden="true"
        className="relative hidden overflow-hidden bg-teal-600 lg:flex lg:flex-col lg:justify-end lg:p-12"
      >
        <div className="absolute -top-24 -right-24 size-96 rounded-full bg-teal-50/10" />
        <div className="absolute top-1/3 -left-16 size-64 rounded-full bg-sand-200/10" />
        <p className="relative max-w-md font-display text-display-sm text-white">
          Plan a trip you can check.
        </p>
        <p className="relative mt-4 max-w-md text-white">
          Every opening time, price and route in your itinerary shows where it came from.
        </p>
      </aside>
    </div>
  );
}
