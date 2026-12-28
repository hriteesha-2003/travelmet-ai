import { Eye } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Button } from "@/design-system/primitives/button";
import { useIsDemo } from "@/features/auth/auth-context";

/**
 * A page the demo can't use, such as /trips/new (T-131). The demo sees why, and its
 * way on; everyone else sees the page. The API refuses the demo's writes either way.
 */
export function ReadOnlyInDemo({ children, title }: { children: ReactNode; title: string }) {
  const demo = useIsDemo();
  if (!demo) return children;
  return (
    <main id="main" className="outline-none mx-auto flex max-w-xl flex-col items-center gap-4 px-6 py-16 text-center">
      <span className="flex size-12 items-center justify-center rounded-full bg-tint-200 text-ink-900">
        <Eye aria-hidden="true" />
      </span>
      <h1 className="font-display text-h2 text-ink-900">{title}</h1>
      <p className="text-ink-600">The demo is read-only. Create an account to plan your own trips.</p>
      <div className="flex flex-wrap justify-center gap-3">
        <Button asChild>
          <Link to="/register">Create an account</Link>
        </Button>
        <Button asChild variant="secondary">
          <Link to="/dashboard">Back to the demo trips</Link>
        </Button>
      </div>
    </main>
  );
}
