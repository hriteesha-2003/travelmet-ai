import { ExternalLink as ExternalIcon } from "lucide-react";

/** ITIN-09: opens in a new tab, never gives the other site this window, and says so. */
export function ExternalLink({ href, label }: { href: string; label: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`${label} (external site, opens in a new tab)`}
      className="inline-flex items-center gap-1 text-small text-primary underline-offset-4 hover:underline"
    >
      {label}
      <ExternalIcon aria-hidden="true" className="size-3.5" />
      <span className="text-caption text-ink-600">external site</span>
    </a>
  );
}
