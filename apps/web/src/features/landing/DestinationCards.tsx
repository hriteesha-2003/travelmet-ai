import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CloudSun, Droplets } from "lucide-react";
import { Link } from "react-router";

import { COVERAGE } from "@/design-system/honest-data/coverage";
import { Reveal } from "@/design-system/motion/Reveal";
import { Badge } from "@/design-system/primitives/badge";
import { apiFetch } from "@/lib/api/client";
import type { FeaturedDestination } from "@/lib/api/generated";
import { cn } from "@/lib/utils";

import { LAUNCH_DESTINATIONS, type Credit, type LaunchDestination } from "./destinations";

const linkStyle = "underline decoration-dotted underline-offset-2 hover:decoration-solid";

/**
 * A photo's credit (DATA-11): its author, linked to the Commons page that describes it,
 * and its licence, linked to the licence. "Cropped" says the copy here was changed, as
 * CC BY-SA asks.
 */
export function PhotoCredit({ credit, className }: { credit: Credit; className?: string }) {
  return (
    <p className={cn("text-caption", className)}>
      Photo (cropped):{" "}
      <a
        href={credit.page}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={`${credit.author}, on Wikimedia Commons (opens in a new tab)`}
        className={linkStyle}
      >
        {credit.author}
      </a>
      ,{" "}
      {credit.licenceUrl ? (
        <a
          href={credit.licenceUrl}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`${credit.licence} licence (opens in a new tab)`}
          className={linkStyle}
        >
          {credit.licence}
        </a>
      ) : (
        credit.licence
      )}
    </p>
  );
}

/** One card's content: the live answer where there is one, the bundled copy otherwise. */
type Card = {
  slug: string;
  name: string;
  place: string;
  plan: string;
  /** Wikipedia's summary, with its link, or the bundled line. */
  text: { value: string; from: string | null };
  photo: { src: string; srcSet?: string; alt: string; credit: Credit };
  weather: FeaturedDestination["weather"];
};

function fromBundle(d: LaunchDestination): Card {
  return {
    slug: d.slug,
    name: d.name,
    place: d.place,
    plan: d.plan,
    text: { value: d.line, from: null },
    photo: { src: d.photo.src, srcSet: d.photo.srcSet, alt: d.photo.alt, credit: d.photo.credit },
    weather: null,
  };
}

function fromApi(f: FeaturedDestination): Card {
  const bundled = LAUNCH_DESTINATIONS.find((d) => d.slug === f.slug);
  const fallback = bundled ? fromBundle(bundled) : null;
  const photo = f.photo
    ? {
        src: f.photo.url,
        alt: `${f.name}, from Wikimedia Commons`,
        credit: { page: f.photo.file_page, author: f.photo.author, licence: f.photo.licence },
      }
    : fallback?.photo;
  return {
    slug: f.slug,
    name: f.name,
    place: fallback?.place ?? f.country ?? "",
    plan: fallback?.plan ?? `/trips/new?destination=${encodeURIComponent(f.name)}`,
    text: f.description
      ? { value: f.description.text, from: f.description.source.url ?? null }
      : (fallback?.text ?? { value: "", from: null }),
    photo: photo ?? { src: "", alt: "", credit: { page: "", author: "", licence: "" } },
    weather: f.weather,
  };
}

function TodaysWeather({ weather }: { weather: NonNullable<Card["weather"]> }) {
  const temps = [weather.t_max_c, weather.t_min_c].map((t) => (t == null ? "–" : `${Math.round(t)}°`)).join(" / ");
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-input bg-brand-50 px-3 py-2 text-small text-ink-900">
      <CloudSun aria-hidden="true" className="size-4 text-brand-600" />
      <span>
        <span className="font-semibold">Today</span> <span className="tabular">{temps}</span>
        {weather.summary && ` · ${weather.summary}`}
      </span>
      {weather.rain_prob != null && (
        <span className="inline-flex items-center gap-1 tabular">
          <Droplets aria-hidden="true" className="size-3.5" />
          {weather.rain_prob}%<span className="sr-only"> chance of rain</span>
        </span>
      )}
      <span className="text-caption text-ink-600">Forecast · Open-Meteo</span>
    </p>
  );
}

/**
 * The launch destinations (DISC-02, T-411, ADR 0073): where Travelmet has curated prices,
 * so a plan comes with its costs. The list, each city's photo and summary, and today's
 * weather come live from the API; until it answers, or if it can't, the bundled photos
 * and lines stand in, with no weather. A card opens Create Trip with the place filled in.
 */
export function DestinationCards() {
  const featured = useQuery({
    queryKey: ["destinations", "featured"],
    queryFn: ({ signal }) => apiFetch<FeaturedDestination[]>("/destinations/featured", { signal }),
    staleTime: 10 * 60_000,
    retry: false,
  });
  const cards = featured.data?.length ? featured.data.map(fromApi) : LAUNCH_DESTINATIONS.map(fromBundle);
  return (
    <section aria-labelledby="destinations" className="mx-auto max-w-6xl px-6 py-20 sm:px-10">
      <p className="text-caption font-semibold tracking-widest text-brand-600 uppercase">Live from the map</p>
      <h2 id="destinations" className="mt-2 font-display text-h1 text-ink-900 md:text-[2.75rem] md:leading-tight">
        Planned in full, <span className="text-gradient">costs included</span>
      </h2>
      <p className="mt-3 max-w-2xl text-ink-600">
        In these cities we keep cited prices for stays, meals, local transport and entry fees. Elsewhere a plan comes
        from map data, without costs.
      </p>
      <ul className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {cards.map((card, i) => (
          <li key={card.slug}>
            <Reveal delay={i * 0.08} className="h-full">
              <article
                aria-labelledby={`destination-${card.slug}`}
                className="lift group relative flex h-full flex-col overflow-hidden rounded-card border border-line bg-surface shadow-sm"
              >
                <div className="relative overflow-hidden">
                  {card.photo.src && (
                    <img
                      src={card.photo.src}
                      srcSet={card.photo.srcSet}
                      sizes="(min-width: 1024px) 360px, (min-width: 640px) 45vw, 100vw"
                      alt={card.photo.alt}
                      width={800}
                      height={600}
                      loading="lazy"
                      decoding="async"
                      className="aspect-[4/3] w-full bg-tint-200 object-cover transition-transform duration-(--duration-page) ease-soft group-hover:scale-105"
                    />
                  )}
                  <span className="absolute top-3 left-3">
                    <Badge variant={COVERAGE.curated.variant}>{COVERAGE.curated.label}</Badge>
                  </span>
                </div>
                <div className="flex flex-1 flex-col gap-3 p-5">
                  <div>
                    <h3 id={`destination-${card.slug}`} className="text-h3 text-ink-900">
                      {card.name}
                    </h3>
                    {card.place && <p className="text-small text-ink-600">{card.place}</p>}
                  </div>
                  {card.weather && <TodaysWeather weather={card.weather} />}
                  <p className="line-clamp-4 text-body text-ink-900">{card.text.value}</p>
                  {card.text.from && (
                    <a
                      href={card.text.from}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="relative z-10 self-start text-caption text-ink-600 underline decoration-dotted underline-offset-2"
                    >
                      From Wikipedia (CC BY-SA)<span className="sr-only"> (opens in a new tab)</span>
                    </a>
                  )}
                  {/* The whole card opens S5: the link's box covers it, below the credits' links. */}
                  <Link
                    to={card.plan}
                    className="mt-auto inline-flex items-center gap-1.5 pt-2 font-semibold text-brand-600 outline-none after:absolute after:inset-0 after:rounded-card focus-visible:after:ring-[3px] focus-visible:after:ring-ring"
                  >
                    Plan a trip to {card.name}
                    <ArrowRight aria-hidden="true" className="size-4 transition-transform group-hover:translate-x-1" />
                  </Link>
                  {card.photo.credit.author && (
                    <PhotoCredit credit={card.photo.credit} className="relative z-10 text-ink-600" />
                  )}
                </div>
              </article>
            </Reveal>
          </li>
        ))}
      </ul>
    </section>
  );
}
