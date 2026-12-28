/**
 * API client: one place for every call to the backend.
 *
 * - Errors arrive as the backend's envelope {error: {code, message, details, request_id}}
 *   (PLAT-03) and are thrown as ApiError.
 * - The access token lives in memory only, never localStorage (blueprint §16.1).
 * - On a 401 the client asks the refresh handler for a new token once, then retries.
 *   The auth feature installs the handler (features/auth/session.ts, T-104).
 */

import type { ErrorBody, ErrorEnvelope } from "./generated";

// Generated from the backend's Pydantic models (T-008); re-exported for callers.
export type { ErrorEnvelope };

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string | null;

  constructor(status: number, envelope: ErrorBody) {
    super(envelope.message);
    this.name = "ApiError";
    this.status = status;
    this.code = envelope.code;
    // Optional in the spec because the backend gives them defaults.
    this.details = envelope.details ?? {};
    this.requestId = envelope.request_id ?? null;
  }
}

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export type RefreshHandler = () => Promise<string | null>;

// Replaced at startup by the auth feature; until then there is nothing to refresh.
let refreshHandler: RefreshHandler = async () => null;

export function setRefreshHandler(handler: RefreshHandler): void {
  refreshHandler = handler;
}

function isErrorEnvelope(body: unknown): body is ErrorEnvelope {
  return (
    typeof body === "object" &&
    body !== null &&
    "error" in body &&
    typeof (body as ErrorEnvelope).error?.code === "string"
  );
}

/**
 * Every API call goes to /api/v1 + the path from blueprint §12.2 (e.g. "/auth/register").
 * The dev proxy (vite.config.ts) and nginx (nginx.conf.template) forward it unchanged.
 */
export const API_BASE = "/api/v1";

async function send(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  return fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "include" });
}

/** Sends the call; on a 401 asks for a new token once and sends it again. */
async function authorized(path: string, init: RequestInit): Promise<Response> {
  let response = await send(path, init);

  // /auth/* calls never trigger a refresh: a wrong password must not cause a
  // refresh-and-retry, and the refresh call itself must not recurse.
  if (response.status === 401 && !path.startsWith("/auth/")) {
    const newToken = await refreshHandler();
    if (newToken) {
      setAccessToken(newToken);
      response = await send(path, init);
    }
  }
  return response;
}

function errorFrom(response: Response, body: unknown): ApiError {
  const envelope = isErrorEnvelope(body)
    ? body.error
    : {
        code: "network_error",
        message: "The server could not be reached.",
        details: {},
        request_id: response.headers.get("x-request-id"),
      };
  return new ApiError(response.status, envelope);
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await authorized(path, init);
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw errorFrom(response, body);
  return body as T;
}

/**
 * A streamed response (server-sent events, T-126). Same auth and errors as apiFetch;
 * the caller reads `response.body`. EventSource can't send the bearer token, so
 * streams are read with fetch (ADR 0012).
 */
export async function apiStream(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "text/event-stream");
  const response = await authorized(path, { ...init, headers });
  if (!response.ok) throw errorFrom(response, await response.json().catch(() => null));
  return response;
}

/**
 * A file the API sends (the .ics export, T-408). Same auth and errors as apiFetch;
 * `name` is the file name from its Content-Disposition, when it gives one.
 */
export async function apiFile(path: string, init: RequestInit = {}): Promise<{ blob: Blob; name: string | null }> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "*/*");
  const response = await authorized(path, { ...init, headers });
  if (!response.ok) throw errorFrom(response, await response.json().catch(() => null));
  const disposition = response.headers.get("Content-Disposition") ?? "";
  return { blob: await response.blob(), name: /filename="([^"]+)"/.exec(disposition)?.[1] ?? null };
}

/**
 * Header the API requires on cookie-bearing calls (/auth/refresh, /auth/logout) as
 * its CSRF check (§16.1). A cross-site form or image cannot send custom headers.
 */
export const CSRF_HEADERS: Readonly<Record<string, string>> = { "X-Travelmet-CSRF": "1" };
