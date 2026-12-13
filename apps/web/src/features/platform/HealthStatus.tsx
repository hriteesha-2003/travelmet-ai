import { Button } from "@/design-system/primitives/button";
import { ApiError } from "@/lib/api/client";

import { useHealth } from "./useHealth";

function Row({ label, value, ok }: { label: string; value: string; ok: boolean }) {
  return (
    <div className="flex items-center justify-between gap-6 py-2">
      <dt className="text-ink-600">{label}</dt>
      <dd className="flex items-center gap-2 font-medium text-ink-900">
        <span
          aria-hidden="true"
          className={`size-2.5 rounded-full ${ok ? "bg-moss-600" : "bg-coral-500"}`}
        />
        {value}
      </dd>
    </div>
  );
}

export function HealthStatus() {
  const { data, error, isPending, refetch, isFetching } = useHealth();

  return (
    <section
      aria-labelledby="health-heading"
      className="w-full max-w-sm rounded-card border border-line bg-surface p-6 shadow-sm"
    >
      <h2 id="health-heading" className="text-h3 text-ink-900">
        System status
      </h2>

      {isPending && <p className="mt-4 text-ink-600">Checking the API…</p>}

      {error && (
        <div role="alert" className="mt-4 text-coral-700">
          <p className="font-medium">API unavailable</p>
          <p className="text-small">
            {error instanceof ApiError ? error.message : "The server could not be reached."}
          </p>
          {error instanceof ApiError && error.requestId && (
            <p className="tabular mt-1 text-caption text-ink-600">Request ID: {error.requestId}</p>
          )}
        </div>
      )}

      {data && (
        <dl className="mt-4 divide-y divide-line">
          <Row label="API" value={data.status} ok={data.status === "ok"} />
          <Row label="Database" value={data.database} ok={data.database === "ok"} />
        </dl>
      )}

      <Button className="mt-5" size="sm" onClick={() => void refetch()} loading={isFetching}>
        {isFetching ? "Checking…" : "Check again"}
      </Button>
    </section>
  );
}
