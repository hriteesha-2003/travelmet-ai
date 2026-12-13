import type * as React from "react"
import { AlertTriangle, Compass } from "lucide-react"

import { cn } from "@/lib/utils"

interface StateProps {
  title: string
  description?: string
  /** Usually a Button, e.g. "Create a trip" or "Try again". */
  action?: React.ReactNode
  icon?: React.ReactNode
  className?: string
}

/** Shown when a list has nothing in it yet. */
function EmptyState({ title, description, action, icon, className }: StateProps) {
  return (
    <div
      data-slot="empty-state"
      className={cn(
        "flex flex-col items-center gap-3 rounded-card border border-dashed border-line bg-surface px-6 py-10 text-center",
        className
      )}
    >
      <span className="flex size-12 items-center justify-center rounded-full bg-sand-200 text-ink-900">
        {icon ?? <Compass aria-hidden="true" />}
      </span>
      <h3 className="text-h3 text-ink-900">{title}</h3>
      {description && <p className="max-w-sm text-small text-ink-600">{description}</p>}
      {action}
    </div>
  )
}

/**
 * Shown when something failed. Pass the API's request ID so the user can quote it;
 * never show stack traces or raw error text (PLAT-03).
 */
function ErrorState({
  title,
  description,
  action,
  requestId,
  className,
}: Omit<StateProps, "icon"> & { requestId?: string | null }) {
  return (
    <div
      data-slot="error-state"
      role="alert"
      className={cn(
        "flex flex-col items-center gap-3 rounded-card border border-coral-500/40 bg-surface px-6 py-10 text-center",
        className
      )}
    >
      <span className="flex size-12 items-center justify-center rounded-full bg-coral-500/10 text-coral-700">
        <AlertTriangle aria-hidden="true" />
      </span>
      <h3 className="text-h3 text-ink-900">{title}</h3>
      {description && <p className="max-w-sm text-small text-ink-600">{description}</p>}
      {requestId && <p className="tabular text-caption text-ink-600">Request ID: {requestId}</p>}
      {action}
    </div>
  )
}

export { EmptyState, ErrorState }
