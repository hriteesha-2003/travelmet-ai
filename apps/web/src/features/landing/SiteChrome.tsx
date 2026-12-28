import { Link } from "react-router";

import { Logo } from "@/design-system/brand/Logo";
import { Button } from "@/design-system/primitives/button";
import { useAuth } from "@/features/auth/auth-context";

/** The public pages' header (S1, T-132): the brand, and the way in or back. */
export function SiteHeader() {
  const { state } = useAuth();
  return (
    <header className="glass sticky top-0 z-40 flex items-center justify-between gap-4 border-x-0 border-t-0 border-b-line/70 px-6 py-3 sm:px-10">
      <Link to="/" aria-label="Travelmet AI, home" className="rounded-xl">
        <Logo />
      </Link>
      <nav aria-label="Account" className="flex gap-2">
        {state.status === "authenticated" ? (
          <Button asChild size="sm">
            <Link to="/dashboard">{state.user.role === "demo" ? "Demo trips" : "Your trips"}</Link>
          </Button>
        ) : (
          <>
            <Button asChild size="sm" variant="ghost">
              <Link to="/login">Log in</Link>
            </Button>
            <Button asChild size="sm">
              <Link to="/register">Sign up</Link>
            </Button>
          </>
        )}
      </nav>
    </header>
  );
}

const FOOTER_LINKS = [
  { to: "/about", label: "About" },
  { to: "/privacy", label: "Privacy" },
  { to: "/terms", label: "Terms" },
] as const;

/** The public pages' footer (S1): About, Privacy and Terms. */
export function SiteFooter() {
  return (
    <footer className="border-t border-line bg-surface px-6 py-10 sm:px-10">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-col gap-2">
          <Logo />
          <p className="text-small text-ink-600">Plans you can check · development build</p>
        </div>
        <nav aria-label="Site" className="flex gap-6">
          {FOOTER_LINKS.map((link) => (
            <Link key={link.to} to={link.to} className="text-small font-medium text-ink-900 hover:underline">
              {link.label}
            </Link>
          ))}
        </nav>
      </div>
    </footer>
  );
}
