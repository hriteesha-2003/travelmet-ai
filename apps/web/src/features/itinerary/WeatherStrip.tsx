import { CloudRain, Thermometer } from "lucide-react";

import { SourceBadge, UnavailableValue } from "@/design-system/honest-data/SourceBadge";
import type { FactWeather } from "@/lib/api/generated";
import { percent } from "@/lib/format";

import { ExternalLink } from "./ExternalLink";

const degrees = (c: number) => `${Math.round(c)}°C`;

/**
 * The day's weather (DATA-05): a forecast, typical for these dates, or unavailable.
 * Open-Meteo's licence (CC BY 4.0) asks for a link next to its data wherever it is
 * shown (ADR 0008), so the credit sits in the strip, not only on the About page.
 */
export function WeatherStrip({ weather }: { weather: FactWeather }) {
  const value = weather.value;
  const openMeteo = value != null && weather.source.name === "Open-Meteo";
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-input bg-paper px-3 py-2 text-small text-ink-900">
      {value ? (
        <>
          <span className="inline-flex items-center gap-1">
            <Thermometer aria-hidden="true" className="size-4 text-ink-600" />
            <span className="sr-only">High </span>
            <span className="tabular">{degrees(value.t_max_c)}</span>
            {value.t_min_c != null && (
              <>
                <span aria-hidden="true" className="text-ink-600">
                  /
                </span>
                <span className="sr-only">, low </span>
                <span className="tabular text-ink-600">{degrees(value.t_min_c)}</span>
              </>
            )}
          </span>
          {value.rain_prob != null && (
            <span className="inline-flex items-center gap-1">
              <CloudRain aria-hidden="true" className="size-4 text-ink-600" />
              <span className="tabular">{percent(value.rain_prob)}</span> chance of rain
            </span>
          )}
        </>
      ) : (
        <span>
          Weather <UnavailableValue source={weather.source} />
        </span>
      )}
      {value && <SourceBadge source={weather.source} />}
      {openMeteo && (
        <ExternalLink href="https://open-meteo.com/" label="Weather data by Open-Meteo.com" className="flex-wrap" />
      )}
    </div>
  );
}
