import type { Activity } from "@/lib/api/generated";

import { ExternalLink } from "./ExternalLink";
import { showable } from "./photos";

/** DATA-03 and DATA-11: a short Wikipedia excerpt and a Commons photo, each credited.
 * Shows nothing when the stop has neither; never a placeholder or a made-up blurb. */
export function PlaceAbout({ activity }: { activity: Activity }) {
  const name = activity.place.name.value ?? "this place";
  const { description } = activity;
  const photo = showable(activity.photo) ? activity.photo : null;
  if (!description && !photo) return null;
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
      {photo && (
        <figure className="flex shrink-0 flex-col gap-1 sm:w-40">
          <img
            src={photo.url}
            alt={`Photo of ${name}`}
            loading="lazy"
            decoding="async"
            referrerPolicy="strict-origin-when-cross-origin"
            className="aspect-[4/3] w-full rounded-input bg-tint-200 object-cover"
          />
          <figcaption className="text-caption text-ink-600">
            {photo.author} · {photo.licence} ·{" "}
            <ExternalLink href={photo.file_page} label="Wikimedia Commons" />
          </figcaption>
        </figure>
      )}
      {description && (
        <div className="flex flex-col gap-1">
          <p className="text-small text-ink-900">{description.text}</p>
          <p className="flex flex-wrap items-center gap-x-1.5 text-caption text-ink-600">
            <span>
              {description.source.attribution ?? "Excerpt from Wikipedia"}
              {description.source.licence && ` · ${description.source.licence}`}
            </span>
            {description.source.url && (
              <ExternalLink href={description.source.url} label="Wikipedia" />
            )}
          </p>
        </div>
      )}
    </div>
  );
}
