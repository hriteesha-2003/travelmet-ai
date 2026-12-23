import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { useAuth } from "@/features/auth/auth-context";

/** The public pages' header (S1, T-132): the brand, and the way in or back. */
export function SiteHeader() {
  const { state } = useAuth();
  return (
    <header className="flex items-center justify-between gap-4 px-6 py-4 sm:px-10">
      <Link to="/" className="font-display text-h3 text-ink-900">
        Travelmet AI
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
    <footer className="border-t border-line bg-surface px-6 py-8 sm:px-10">
      <div className="mx-auto flex max-w-5xl flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-small text-ink-600">Travelmet AI · development build</p>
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
