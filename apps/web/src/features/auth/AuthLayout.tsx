import { BadgeCheck, ShieldCheck, Wallet } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Logo } from "@/design-system/brand/Logo";

const POINTS = [
  { icon: BadgeCheck, text: "Every opening time, price and route shows its source" },
  { icon: ShieldCheck, text: "Each day is checked against hours, travel times and budget" },
  { icon: Wallet, text: "Costs as low, typical and high, in your currency" },
] as const;

/**
 * S2 layout: the form on a card on the left, the brand panel on the right (large
 * screens only): the hero gradient with what every plan does (ADR 0071). No photos:
 * the panel needs none we'd have to license.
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
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <main id="main" className="outline-none flex flex-col px-6 py-6 sm:px-10">
        <Link to="/" aria-label="Travelmet AI, home" className="self-start rounded-xl">
          <Logo />
        </Link>
        <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center py-10">
          <div className="rounded-sheet border border-line bg-surface p-7 shadow-lg sm:p-9">
            <h1 className="font-display text-h1 text-ink-900">{title}</h1>
            <p className="mt-2 text-ink-600">{subtitle}</p>
            <div className="mt-8">{children}</div>
          </div>
        </div>
      </main>
      <aside
        aria-hidden="true"
        className="relative isolate hidden overflow-hidden bg-ink-900 bg-hero-gradient lg:flex lg:flex-col lg:justify-center lg:p-14"
      >
        <div className="absolute -top-24 -right-24 -z-10 size-96 rounded-full bg-brand-50/10" />
        <div className="absolute bottom-10 -left-16 -z-10 size-64 rounded-full bg-tint-200/10" />
        <p className="max-w-md font-display text-display-sm text-white">
          Plan a trip you can <span className="text-gradient-light">check.</span>
        </p>
        <ul className="mt-10 flex max-w-md flex-col gap-4">
          {POINTS.map(({ icon: Icon, text }) => (
            <li key={text} className="glass-dark flex items-center gap-4 rounded-card p-4 text-white shadow-lg">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-gradient shadow-glow">
                <Icon className="size-5" />
              </span>
              {text}
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
