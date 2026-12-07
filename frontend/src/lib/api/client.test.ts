import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { apiRequest } from "./client";

const healthSchema = z.object({
  status: z.literal("healthy"),
  service: z.literal("opspilot-api"),
});

const healthResponse = {
  status: "healthy",
  service: "opspilot-api",
};

const fetchMock = vi.fn<typeof fetch>();

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("apiRequest", () => {
  it("supports nested endpoints and encoded query parameters", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(healthResponse),
    );

    await apiRequest(
      "/incidents/active?status=open&limit=100&search=demo%20api",
      healthSchema,
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/incidents/active?status=open&limit=100&search=demo%20api",
      expect.objectContaining({
        mode: "same-origin",
      }),
    );
  });

  it("supports POST requests without a body", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(healthResponse, 201),
    );

    await apiRequest("/test", healthSchema, {
      method: "POST",
    });

    const [, options] = fetchMock.mock.calls[0];

    expect(options?.method).toBe("POST");
    expect(options?.body).toBeUndefined();

    expect(
      new Headers(options?.headers).has("Content-Type"),
    ).toBe(false);
  });

  it("rejects GET requests containing a body", async () => {
    await expect(
      apiRequest("/health", healthSchema, {
        body: { unexpected: true },
      }),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects invalid authorization headers", async () => {
    await expect(
      apiRequest("/health", healthSchema, {
        token: "invalid\nheader",
      }),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([1n, Symbol("unsupported")])(
    "rejects nonserializable request bodies",
    async (body) => {
      await expect(
        apiRequest("/test", healthSchema, {
          method: "POST",
          body,
        }),
      ).rejects.toMatchObject({
        code: "invalid_request",
      });

      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("preserves cancellation with a custom abort reason", async () => {
    const controller = new AbortController();

    const reason = new Error("Cancelled by operator");

    controller.abort(reason);

    fetchMock.mockRejectedValueOnce(reason);

    await expect(
      apiRequest("/health", healthSchema, {
        signal: controller.signal,
      }),
    ).rejects.toBe(reason);
  });

  it("preserves cancellation during response parsing", async () => {
    const response = jsonResponse(healthResponse);

    const error = new DOMException(
      "Request aborted",
      "AbortError",
    );

    vi.spyOn(response, "json").mockRejectedValueOnce(error);

    fetchMock.mockResolvedValueOnce(response);

    await expect(
      apiRequest("/health", healthSchema),
    ).rejects.toBe(error);
  });

  it("normalizes non-cancellation DOM exceptions", async () => {
    fetchMock.mockRejectedValueOnce(
      new DOMException(
        "Sensitive internal failure",
        "DataError",
      ),
    );

    await expect(
      apiRequest("/health", healthSchema),
    ).rejects.toMatchObject({
      code: "network_error",
      message: "API request failed: network_error",
    });
  });

  it("does not attach authentication when no token is supplied", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(healthResponse));

    await apiRequest("/health", healthSchema);

    const [, options] = fetchMock.mock.calls[0];

    const headers = new Headers(options?.headers);

    expect(headers.get("Accept")).toBe("application/json");

    expect(headers.has("Authorization")).toBe(false);
  });

  it("attaches the supplied operator bearer token", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ items: [] }));

    await apiRequest(
      "/incidents",
      z.object({
        items: z.array(z.unknown()),
      }),
      {
        token: "test-operator-token",
      },
    );

    const [, options] = fetchMock.mock.calls[0];

    const headers = new Headers(options?.headers);

    expect(headers.get("Authorization")).toBe("Bearer test-operator-token");
  });

  it("serializes authenticated POST request bodies", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ id: "test-id" }, 201));

    const body = {
      decision: "approved",
      reason: "Approved for testing",
    };

    const result = await apiRequest("/test", z.object({ id: z.string() }), {
      method: "POST",
      token: "test-operator-token",
      body,
    });

    expect(result).toEqual({ id: "test-id" });

    const [, options] = fetchMock.mock.calls[0];

    expect(options?.method).toBe("POST");

    expect(options?.body).toBe(JSON.stringify(body));

    expect(new Headers(options?.headers).get("Content-Type")).toBe(
      "application/json",
    );
  });

  it.each([401, 403, 409, 422, 500, 503])(
    "returns a sanitized HTTP error for status %i",
    async (status) => {
      fetchMock.mockResolvedValueOnce(
        jsonResponse({ detail: "Sensitive internal error" }, status),
      );

      await expect(apiRequest("/health", healthSchema)).rejects.toMatchObject({
        code: "http_error",
        status,
      });
    },
  );

  it("rejects responses that violate the expected schema", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        status: "unexpected",
      }),
    );

    await expect(apiRequest("/health", healthSchema)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("rejects malformed JSON responses", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response("not-json", {
        status: 200,
      }),
    );

    await expect(apiRequest("/health", healthSchema)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("normalizes network failures", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));

    await expect(apiRequest("/health", healthSchema)).rejects.toMatchObject({
      code: "network_error",
    });
  });

  it("preserves request cancellation", async () => {
    const controller = new AbortController();

    const error = new DOMException("Request aborted", "AbortError");

    fetchMock.mockRejectedValueOnce(error);

    const request = apiRequest("/health", healthSchema, {
      signal: controller.signal,
    });

    await expect(request).rejects.toBe(error);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({
        signal: controller.signal,
      }),
    );
  });

  it.each([
    "https://external.example.com",
    "//external.example.com",
    "/../health",
    "/%2e%2e/health",
    "",
    "/health/../ready",
    "/%252e%252e/health",
    "/\\external.example.com",
    "/health#fragment",
    "/health\n",
  ])("rejects unsafe API paths: %s", async (path) => {
    await expect(
      apiRequest(path, healthSchema, {
        token: "test-operator-token",
      }),
    ).rejects.toMatchObject({
      code: "invalid_path",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });
});
