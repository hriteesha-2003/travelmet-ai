import { ExternalLink as ExternalIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * ITIN-09: opens in a new tab, never gives the other site this window, and says so.
 * `flex-wrap` in className lets a long label keep its words together on a phone.
 */
export function ExternalLink({ href, label, className }: { href: string; label: string; className?: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`${label} (external site, opens in a new tab)`}
      className={cn(
        "inline-flex items-center gap-1 text-small text-primary underline-offset-4 hover:underline",
        className,
      )}
    >
      {label}
      <ExternalIcon aria-hidden="true" className="size-3.5" />
      <span className="text-caption text-ink-600">external site</span>
    </a>
  );
}
