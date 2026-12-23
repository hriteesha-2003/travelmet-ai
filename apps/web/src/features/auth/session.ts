/**
 * Session calls (T-104, §16.1): login, demo, register, refresh, logout, me.
 *
 * The access token stays in memory (client.ts); the refresh token is an httpOnly
 * cookie the browser sends to /api/v1/auth only, so this code never sees it.
 *
 * Refresh must never run twice at once with the same cookie: the API treats a
 * second use of a rotated token as theft and ends the sign-in (AUTH-09). So:
 * - within a tab, concurrent callers share one in-flight request;
 * - across tabs, a Web Lock makes them take turns. The cookie jar is shared, so
 *   the second tab sends the cookie the first tab just received.
 */

import { ApiError, CSRF_HEADERS, apiFetch, setAccessToken } from "@/lib/api/client";
import type {
  LoginRequestWritable,
  RegisterRequestWritable,
  SessionResponse,
  UserPublic,
} from "@/lib/api/generated";

export type { SessionResponse, UserPublic };

const REFRESH_LOCK = "travelmet-auth-refresh";

function post<T>(path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  return apiFetch<T>(path, {
    method: "POST",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function login(credentials: LoginRequestWritable): Promise<SessionResponse> {
  const session = await post<SessionResponse>("/auth/login", credentials);
  setAccessToken(session.access_token);
  return session;
}

/** One click into the read-only demo account (DISC-04, T-131): no email or password. */
export async function demoLogin(): Promise<SessionResponse> {
  const session = await post<SessionResponse>("/auth/demo");
  setAccessToken(session.access_token);
  return session;
}

export function register(details: RegisterRequestWritable): Promise<UserPublic> {
  return post<UserPublic>("/auth/register", details);
}

export async function logout(): Promise<void> {
  try {
    await post<null>("/auth/logout", undefined, { ...CSRF_HEADERS });
  } finally {
    // Signed out locally even if the network call failed.
    setAccessToken(null);
  }
}

export function fetchMe(): Promise<UserPublic> {
  return apiFetch<UserPublic>("/auth/me");
}

async function refreshOnce(): Promise<SessionResponse | null> {
  try {
    const session = await post<SessionResponse>("/auth/refresh", undefined, { ...CSRF_HEADERS });
    setAccessToken(session.access_token);
    return session;
  } catch (error) {
    // 401: no cookie, expired, revoked or reused → simply signed out.
    if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
      setAccessToken(null);
      return null;
    }
    throw error; // network or server trouble: let the caller decide
  }
}

let inFlight: Promise<SessionResponse | null> | null = null;

/** New access token from the refresh cookie, or null if there is no valid session. */
export function refreshSession(): Promise<SessionResponse | null> {
  inFlight ??= (async () => {
    try {
      const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
      return locks ? await locks.request(REFRESH_LOCK, refreshOnce) : await refreshOnce();
    } finally {
      inFlight = null;
    }
  })();
  return inFlight;
}
