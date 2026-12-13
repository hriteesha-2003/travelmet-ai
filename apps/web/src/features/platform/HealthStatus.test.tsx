import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { makeQueryClient } from "../../app/query-client";
import { HealthStatus } from "./HealthStatus";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderWithQuery() {
  const client = makeQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  return render(
    <QueryClientProvider client={client}>
      <HealthStatus />
    </QueryClientProvider>,
  );
}

describe("HealthStatus", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows API and database status from /health", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(200, { status: "ok", database: "ok" }));
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery();

    expect(await screen.findByText("API")).toBeInTheDocument();
    expect(screen.getByText("Database")).toBeInTheDocument();
    expect(screen.getAllByText("ok")).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/health", expect.anything());
  });

  it("shows the error envelope message and request ID when the API fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse(503, {
          error: {
            code: "service_unavailable",
            message: "Service temporarily unavailable.",
            details: {},
            request_id: "req-123",
          },
        }),
      ),
    );

    renderWithQuery();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("API unavailable");
    expect(alert).toHaveTextContent("Service temporarily unavailable.");
    expect(alert).toHaveTextContent("req-123");
  });
});
