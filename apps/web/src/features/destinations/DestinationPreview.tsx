import type { DestinationSuggestion } from "@/lib/api/generated";

/**
 * What a chosen destination resolves to (TRIP-03). Temporary home on the dashboard
 * until the Create Trip screen (T-110) uses the combobox in its form.
 */
export function DestinationPreview({ place }: { place: DestinationSuggestion }) {
  const rows: [string, string][] = [
    ["Name", place.name],
    ["Country", place.country ?? "Unavailable"],
    ["Coordinates", `${place.lat.toFixed(4)}, ${place.lon.toFixed(4)}`],
    ["Time zone", place.time_zone.value ?? "Unavailable"],
  ];
  return (
    <dl
      aria-label="Selected destination"
      className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1 rounded-md border border-line bg-surface p-4 text-sm"
    >
      {rows.map(([term, detail]) => (
        <div key={term} className="contents">
          <dt className="text-ink-600">{term}</dt>
          <dd className="tabular text-ink-900">{detail}</dd>
        </div>
      ))}
      <dt className="text-ink-600">Source</dt>
      <dd className="text-ink-900">
        {place.source.url ? (
          <a className="underline underline-offset-2" href={place.source.url} target="_blank" rel="noreferrer">
            {place.source.name} · {place.source.attribution}
          </a>
        ) : (
          place.source.name
        )}
      </dd>
    </dl>
  );
}
