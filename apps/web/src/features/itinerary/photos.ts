/** Photos come from Wikimedia Commons' file server only: the CSP's img-src allows it. */
export const PHOTO_ORIGIN = "https://upload.wikimedia.org";

const ALLOWED = [
  /^public domain$/,
  /^pd(-.*)?$/,
  /^cc0( 1\.0)?$/,
  /^cc[ -]by( \d(\.\d)?)?$/,
  /^cc[ -]by-sa( \d(\.\d)?)?$/,
];
const REFUSED = ["-nc", " nc", "-nd", " nd", "fair use", "non-free"];

/** DATA-11, §8.9: the same allowlist the API applies (app/core/licences.py). The API
 * never sends any other licence; this keeps one out even if it did. */
export function allowedLicence(licence: string | null | undefined): boolean {
  if (!licence) return false;
  const name = licence.split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  if (REFUSED.some((word) => name.includes(word))) return false;
  return ALLOWED.some((rule) => rule.test(name));
}

function fromCommons(url: string): boolean {
  try {
    return new URL(url).origin === PHOTO_ORIGIN;
  } catch {
    return false;
  }
}

/** Shown only when it is on the allowlist and served by Commons. */
export function showable(photo: { url: string; licence: string } | null | undefined): boolean {
  return !!photo && allowedLicence(photo.licence) && fromCommons(photo.url);
}
