import { Eye } from "lucide-react";
import { Link } from "react-router";

import { buttonVariants } from "@/design-system/primitives/button";
import { useIsDemo } from "@/features/auth/auth-context";

/** On every signed-in page of the demo (T-131): what it is, and the way out. */
export function DemoBanner() {
  const demo = useIsDemo();
  if (!demo) return null;
  return (
    <aside
      aria-label="Demo"
      className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-sand-200 px-6 py-3 text-small text-ink-900"
    >
      <p className="flex items-center gap-2">
        <Eye aria-hidden="true" className="size-4 shrink-0" />
        <span>
          You're in the read-only demo. These trips were planned by Travelmet and saved, so you can look
          around but not change them.
        </span>
      </p>
      <Link to="/register" className={buttonVariants({ size: "sm", variant: "secondary" })}>
        Create your own account
      </Link>
    </aside>
  );
}
