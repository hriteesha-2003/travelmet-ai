import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

import { COVERAGE } from "@/design-system/honest-data/coverage";
import { Badge } from "@/design-system/primitives/badge";
import { cn } from "@/lib/utils";

import { LAUNCH_DESTINATIONS, type Credit } from "./destinations";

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
      <a
        href={credit.licenceUrl}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={`${credit.licence} licence (opens in a new tab)`}
        className={linkStyle}
      >
        {credit.licence}
      </a>
    </p>
  );
}

/**
 * The launch destinations (DISC-02, T-411): where Travelmet has curated prices, so a
 * plan comes with its costs. A card opens Create Trip with the place filled in, as the
 * search above does.
 */
export function DestinationCards() {
  return (
    <section aria-labelledby="destinations" className="mx-auto max-w-5xl px-6 py-16 sm:px-10">
      <h2 id="destinations" className="font-display text-h2 text-ink-900">
        Planned in full, costs included
      </h2>
      <p className="mt-3 max-w-2xl text-ink-600">
        In these cities we keep cited prices for stays, meals, local transport and entry fees. Elsewhere a plan comes
        from map data, without costs.
      </p>
      <ul className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {LAUNCH_DESTINATIONS.map(({ slug, name, place, line, photo, plan }) => (
          <li key={slug}>
            <article
              aria-labelledby={`destination-${slug}`}
              className="relative flex h-full flex-col overflow-hidden rounded-card border border-line bg-surface shadow-sm transition-shadow hover:shadow-md"
            >
              <img
                src={photo.src}
                srcSet={photo.srcSet}
                sizes="(min-width: 1024px) 320px, (min-width: 640px) 45vw, 100vw"
                alt={photo.alt}
                width={800}
                height={600}
                loading="lazy"
                decoding="async"
                className="aspect-[4/3] w-full bg-sand-200 object-cover"
              />
              <div className="flex flex-1 flex-col gap-2 p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 id={`destination-${slug}`} className="text-h3 text-ink-900">
                    {name}
                  </h3>
                  <Badge variant={COVERAGE.curated.variant}>{COVERAGE.curated.label}</Badge>
                </div>
                <p className="text-small text-ink-600">{place}</p>
                <p className="text-body text-ink-900">{line}</p>
                {/* The whole card opens S5: the link's box covers it, below the credit's links. */}
                <Link
                  to={plan}
                  className="mt-auto inline-flex items-center gap-1.5 pt-2 font-medium text-teal-600 outline-none after:absolute after:inset-0 after:rounded-card focus-visible:after:ring-[3px] focus-visible:after:ring-ring"
                >
                  Plan a trip to {name}
                  <ArrowRight aria-hidden="true" className="size-4" />
                </Link>
                <PhotoCredit credit={photo.credit} className="relative z-10 text-ink-600" />
              </div>
            </article>
          </li>
        ))}
      </ul>
    </section>
  );
}
