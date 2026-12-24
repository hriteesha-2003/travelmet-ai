/**
 * The `?next=` path to return to after signing in, if it is safe.
 *
 * Only same-site paths: "/trips/1" yes; "https://evil.example", "//evil.example"
 * and "/\\evil.example" (browsers treat both as other sites) no. Otherwise a link
 * to /login?next=… could send someone to a look-alike site after they sign in.
 */
export function safeNext(next: string | null): string | null {
  if (!next || !next.startsWith("/")) return null;
  if (next.startsWith("//") || next.startsWith("/\\")) return null;
  if (next.startsWith("/login") || next.startsWith("/register")) return null;
  return next;
}

/** Where a new account goes first: S3 onboarding, then on to `after` (T-106, PREF-01). */
export function onboardingThen(after: string): string {
  return `/onboarding?next=${encodeURIComponent(after)}`;
}
