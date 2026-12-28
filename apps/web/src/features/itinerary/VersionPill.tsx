import { Badge } from "@/design-system/primitives/badge";
import type { VersionRead } from "@/lib/api/generated";

const STATUS: Record<VersionRead["status"], { label: string; variant: "info" | "warning" | "success" | "sand" }> = {
  proposed: { label: "Ready for review", variant: "info" },
  needs_review: { label: "Needs review", variant: "warning" },
  approved: { label: "Approved", variant: "success" },
  rejected: { label: "Rejected", variant: "sand" },
  superseded: { label: "Replaced", variant: "sand" },
};

/** The version's status (ITIN-02), as words, not colour alone. */
export function VersionPill({ version }: { version: Pick<VersionRead, "status" | "version"> }) {
  const status = STATUS[version.status];
  return (
    <span className="inline-flex items-center gap-2">
      <Badge variant={status.variant}>{status.label}</Badge>
      <span className="text-caption text-ink-600">Version {version.version}</span>
    </span>
  );
}
