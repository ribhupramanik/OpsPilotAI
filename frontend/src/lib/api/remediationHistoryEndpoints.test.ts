import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { listRemediationAttempts } from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "a".repeat(64);

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const investigationId = "4a57e644-73de-40d4-9946-d3be5d7af6f0";

const attemptId = "7c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const planned = {
  id: attemptId,
  investigation_id: investigationId,
  incident_id: incidentId,
  incident_title: "demo-api: Elevated error rate",
  service_name: "demo-api",
  model_name: "openai/gpt-oss-20b",
  status: "planned",
  risk_level: "medium",
  changes_state: true,
  requires_approval: true,
  created_at: "2026-12-09T04:55:00Z",
};

const diagnostic = {
  ...planned,
  risk_level: "low",
  changes_state: false,
  requires_approval: false,
};

const abstained = {
  ...planned,
  status: "abstained",
  risk_level: null,
  changes_state: null,
  requires_approval: null,
};

const failed = {
  ...abstained,
  status: "failed",
};

const history = {
  items: [planned],
  limit: 20,
  offset: 0,
};

function respond(body: unknown, status = 200) {
  fetchMock.mockResolvedValueOnce(
    new Response(JSON.stringify(body), {
      status,
      headers: {
        "Content-Type": "application/json",
      },
    }),
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Remediation history API", () => {
  it("retrieves persisted remediation history with authenticated default pagination", async () => {
    respond(history);

    await expect(listRemediationAttempts(token)).resolves.toEqual(history);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe("/api/remediation-attempts?limit=20&offset=0");

    expect(options?.method).toBe("GET");
    expect(options?.body).toBeUndefined();
    expect(options?.cache).toBe("no-store");

    const headers = new Headers(options?.headers);

    expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

    expect(headers.get("Accept")).toBe("application/json");
  });

  it("forwards cancellation signals", async () => {
    const controller = new AbortController();

    respond(history);

    await listRemediationAttempts(token, {}, controller.signal);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });

  it("accepts diagnostic-only remediation summaries", async () => {
    const response = {
      ...history,
      items: [diagnostic],
    };

    respond(response);

    await expect(listRemediationAttempts(token)).resolves.toEqual(response);
  });

  it.each([abstained, failed])(
    "accepts persisted non-planned outcomes: $status",
    async (attempt) => {
      const response = {
        ...history,
        items: [attempt],
      };

      respond(response);

      await expect(listRemediationAttempts(token)).resolves.toEqual(response);
    },
  );

  it("accepts empty remediation history", async () => {
    const empty = {
      items: [],
      limit: 20,
      offset: 0,
    };

    respond(empty);

    await expect(listRemediationAttempts(token)).resolves.toEqual(empty);
  });

  it("applies investigation-specific filtering", async () => {
    respond(history);

    await listRemediationAttempts(token, {
      investigation_id: investigationId,
    });

    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://localhost");

    expect(url.pathname).toBe("/api/remediation-attempts");

    expect(url.searchParams.get("investigation_id")).toBe(investigationId);

    expect(url.searchParams.get("limit")).toBe("20");
    expect(url.searchParams.get("offset")).toBe("0");
  });

  it.each([
    ["planned", planned],
    ["abstained", abstained],
    ["failed", failed],
  ] as const)("filters remediation outcomes by %s", async (status, attempt) => {
    const response = {
      ...history,
      items: [attempt],
    };

    respond(response);

    await expect(
      listRemediationAttempts(token, {
        status,
      }),
    ).resolves.toEqual(response);

    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://localhost");

    expect(url.searchParams.get("status")).toBe(status);
  });

  it("combines investigation, outcome and pagination filters", async () => {
    const response = {
      items: [planned],
      limit: 5,
      offset: 10,
    };

    respond(response);

    await expect(
      listRemediationAttempts(token, {
        investigation_id: investigationId,
        status: "planned",
        limit: 5,
        offset: 10,
      }),
    ).resolves.toEqual(response);

    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://localhost");

    expect(Object.fromEntries(url.searchParams.entries())).toEqual({
      investigation_id: investigationId,
      status: "planned",
      limit: "5",
      offset: "10",
    });
  });

  it.each([
    { investigation_id: "invalid-uuid" },
    { status: "unknown" },
    { limit: 0 },
    { limit: 101 },
    { limit: 1.5 },
    { offset: -1 },
    { offset: 1.5 },
    { limit: "20" },
    { offset: "0" },
    { unexpected: true },
  ])("rejects invalid remediation history filters: %j", async (filters) => {
    await expect(
      listRemediationAttempts(
        token,
        filters as Parameters<typeof listRemediationAttempts>[1],
      ),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    { id: "invalid-uuid" },
    { investigation_id: "invalid-uuid" },
    { incident_id: "invalid-uuid" },
    { incident_title: "" },
    { service_name: "" },
    { model_name: "" },
    { status: "unknown" },
    { created_at: "invalid-timestamp" },
    { created_at: "2026-12-09T04:55:00" },
    { risk_level: "critical" },
    { changes_state: "true" },
    { requires_approval: "true" },
    { risk_level: null },
    { changes_state: null },
    { requires_approval: null },
  ])("rejects malformed remediation summaries: %j", async (overrides) => {
    respond({
      ...history,
      items: [
        {
          ...planned,
          ...overrides,
        },
      ],
    });

    await expect(listRemediationAttempts(token)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([
    { risk_level: "low" },
    { risk_level: "high" },
    { changes_state: false },
    { requires_approval: false },
  ])(
    "rejects inconsistent state-changing classifications: %j",
    async (overrides) => {
      respond({
        ...history,
        items: [
          {
            ...planned,
            ...overrides,
          },
        ],
      });

      await expect(listRemediationAttempts(token)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    { risk_level: "medium" },
    { risk_level: "high" },
    { changes_state: true },
    { requires_approval: true },
  ])(
    "rejects inconsistent diagnostic classifications: %j",
    async (overrides) => {
      respond({
        ...history,
        items: [
          {
            ...diagnostic,
            ...overrides,
          },
        ],
      });

      await expect(listRemediationAttempts(token)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    { ...abstained, risk_level: "low" },
    { ...abstained, changes_state: false },
    { ...abstained, requires_approval: false },
    { ...failed, risk_level: "medium" },
    { ...failed, changes_state: true },
    { ...failed, requires_approval: true },
  ])(
    "rejects policy classifications on non-planned outcomes: %j",
    async (attempt) => {
      respond({
        ...history,
        items: [attempt],
      });

      await expect(listRemediationAttempts(token)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    { items: null },
    { items: {} },
    { limit: 0 },
    { limit: 101 },
    { limit: 1.5 },
    { offset: -1 },
    { offset: 1.5 },
  ])("rejects malformed response envelopes: %j", async (overrides) => {
    respond({
      ...history,
      ...overrides,
    });

    await expect(listRemediationAttempts(token)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("rejects attempts belonging to another investigation", async () => {
    respond({
      ...history,
      items: [
        {
          ...planned,
          investigation_id: incidentId,
        },
      ],
    });

    await expect(
      listRemediationAttempts(token, {
        investigation_id: investigationId,
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("accepts equivalent investigation UUID casing", async () => {
    respond(history);

    await expect(
      listRemediationAttempts(token, {
        investigation_id: investigationId.toUpperCase(),
      }),
    ).resolves.toEqual(history);
  });

  it("rejects outcomes outside the requested filter", async () => {
    respond(history);

    await expect(
      listRemediationAttempts(token, {
        status: "failed",
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([{ limit: 10 }, { offset: 20 }])(
    "rejects inconsistent pagination metadata: %j",
    async (overrides) => {
      respond({
        ...history,
        ...overrides,
      });

      await expect(listRemediationAttempts(token)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it("rejects responses exceeding the requested page size", async () => {
    respond({
      items: [
        planned,
        {
          ...diagnostic,
          id: incidentId,
        },
      ],
      limit: 1,
      offset: 0,
    });

    await expect(
      listRemediationAttempts(token, {
        limit: 1,
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("rejects duplicate remediation attempt identifiers", async () => {
    respond({
      ...history,
      items: [
        planned,
        {
          ...planned,
          id: attemptId.toUpperCase(),
        },
      ],
    });

    await expect(listRemediationAttempts(token)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([401, 403, 503])(
    "preserves sanitized HTTP errors with status %s",
    async (status) => {
      respond(
        {
          detail: "Sensitive internal information",
        },
        status,
      );

      await expect(listRemediationAttempts(token)).rejects.toMatchObject({
        code: "http_error",
        status,
      });
    },
  );

  it("does not automatically retry failed network requests", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Sensitive network information"));

    await expect(listRemediationAttempts(token)).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
