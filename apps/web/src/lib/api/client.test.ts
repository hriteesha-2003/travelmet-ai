import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch, setAccessToken, setRefreshHandler } from "./client";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const unauthorized = {
  error: { code: "auth_required", message: "Please sign in.", details: {}, request_id: "r1" },
};

describe("apiFetch", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAccessToken(null);
    setRefreshHandler(async () => null);
  });

  it("returns parsed JSON on success", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(200, { status: "ok" })));

    await expect(apiFetch("/health")).resolves.toEqual({ status: "ok" });
  });

  it("fills defaults when the envelope omits optional fields", async () => {
    // The generated ErrorBody type marks details and request_id optional.
    const minimal = { error: { code: "not_found", message: "Not found." } };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(404, minimal)));

    const error = await apiFetch("/nope").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ code: "not_found", details: {}, requestId: null });
  });

  it("throws ApiError carrying the envelope's code and request ID", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(401, unauthorized)));

    const error = await apiFetch("/api/v1/me").catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 401, code: "auth_required", requestId: "r1" });
  });

  it("on 401 refreshes the token once and retries with the new token", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(401, unauthorized))
      .mockResolvedValueOnce(jsonResponse(200, { id: "u1" }));
    vi.stubGlobal("fetch", fetchMock);
    setRefreshHandler(async () => "new-token");

    await expect(apiFetch("/api/v1/me")).resolves.toEqual({ id: "u1" });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const retryHeaders = new Headers(fetchMock.mock.calls[1]?.[1]?.headers);
    expect(retryHeaders.get("Authorization")).toBe("Bearer new-token");
  });
});
