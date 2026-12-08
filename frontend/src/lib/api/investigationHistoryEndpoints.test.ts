import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { listInvestigations } from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const validToken = "a".repeat(64);

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const investigationId = "b83dca31-5f1c-4c12-a2c8-712ae2983bcd";

const summary = {
  id: investigationId,
  incident_id: incidentId,
  incident_title: "demo-api: Elevated error rate",
  service_name: "demo-api",
  model_name: "openai/gpt-oss-20b",
  status: "completed",
  created_at: "2026-12-08T06:11:00Z",
};

const history = {
  items: [summary],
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

describe("Investigation history API", () => {
  it("retrieves persisted investigations with default pagination", async () => {
    respond(history);

    await expect(listInvestigations(validToken)).resolves.toEqual(history);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe("/api/investigations?limit=20&offset=0");

    expect(options?.method).toBe("GET");
    expect(options?.cache).toBe("no-store");
    expect(options?.body).toBeUndefined();

    const headers = new Headers(options?.headers);

    expect(headers.get("Authorization")).toBe(`Bearer ${validToken}`);

    expect(headers.get("Accept")).toBe("application/json");
  });

  it("forwards cancellation signals", async () => {
    const controller = new AbortController();

    respond(history);

    await listInvestigations(validToken, {}, controller.signal);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });

  it("applies incident-specific history filtering", async () => {
    respond(history);

    await listInvestigations(validToken, {
      incident_id: incidentId,
    });

    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://localhost");

    expect(url.pathname).toBe("/api/investigations");

    expect(url.searchParams.get("incident_id")).toBe(incidentId);

    expect(url.searchParams.get("limit")).toBe("20");

    expect(url.searchParams.get("offset")).toBe("0");
  });

  it.each(["completed", "insufficient_evidence", "failed"] as const)(
    "filters investigations with outcome %s",
    async (status) => {
      const filtered = {
        ...history,
        items: [
          {
            ...summary,
            status,
          },
        ],
      };

      respond(filtered);

      await expect(
        listInvestigations(validToken, {
          status,
        }),
      ).resolves.toEqual(filtered);

      const url = new URL(
        String(fetchMock.mock.calls[0][0]),
        "http://localhost",
      );

      expect(url.searchParams.get("status")).toBe(status);
    },
  );

  it("combines incident, status and pagination filters", async () => {
    const filtered = {
      items: [summary],
      limit: 5,
      offset: 10,
    };

    respond(filtered);

    await expect(
      listInvestigations(validToken, {
        incident_id: incidentId,
        status: "completed",
        limit: 5,
        offset: 10,
      }),
    ).resolves.toEqual(filtered);

    const url = new URL(String(fetchMock.mock.calls[0][0]), "http://localhost");

    expect(Object.fromEntries(url.searchParams.entries())).toEqual({
      incident_id: incidentId,
      status: "completed",
      limit: "5",
      offset: "10",
    });
  });

  it("accepts an empty investigation history", async () => {
    const empty = {
      items: [],
      limit: 20,
      offset: 0,
    };

    respond(empty);

    await expect(listInvestigations(validToken)).resolves.toEqual(empty);
  });

  it.each([
    { incident_id: "invalid-uuid" },
    { status: "unknown" },
    { limit: 0 },
    { limit: 101 },
    { limit: 1.5 },
    { offset: -1 },
    { offset: 1.5 },
    { limit: "20" },
    { offset: "0" },
    { unexpected: true },
  ])("rejects invalid investigation history filters: %j", async (filters) => {
    await expect(
      listInvestigations(
        validToken,
        filters as Parameters<typeof listInvestigations>[1],
      ),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    { id: "invalid-uuid" },
    { incident_id: "invalid-uuid" },
    { incident_title: "" },
    { service_name: "" },
    { model_name: "" },
    { status: "unknown" },
    { created_at: "invalid-timestamp" },
    { created_at: "2026-12-08T06:11:00" },
  ])("rejects malformed investigation summaries: %j", async (overrides) => {
    respond({
      ...history,
      items: [
        {
          ...summary,
          ...overrides,
        },
      ],
    });

    await expect(listInvestigations(validToken)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([
    { items: null },
    { items: {} },
    { limit: 0 },
    { limit: 101 },
    { limit: 1.5 },
    { offset: -1 },
    { offset: 1.5 },
  ])("rejects malformed history response envelopes: %j", async (overrides) => {
    respond({
      ...history,
      ...overrides,
    });

    await expect(listInvestigations(validToken)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("rejects investigation records belonging to another incident", async () => {
    respond({
      ...history,
      items: [
        {
          ...summary,
          incident_id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
        },
      ],
    });

    await expect(
      listInvestigations(validToken, {
        incident_id: incidentId,
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("accepts equivalent UUID casing", async () => {
    respond(history);

    await expect(
      listInvestigations(validToken, {
        incident_id: incidentId.toUpperCase(),
      }),
    ).resolves.toEqual(history);
  });

  it("rejects investigation outcomes outside the requested filter", async () => {
    respond(history);

    await expect(
      listInvestigations(validToken, {
        status: "failed",
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([{ limit: 10 }, { offset: 20 }])(
    "rejects unexpected pagination metadata: %j",
    async (overrides) => {
      respond({
        ...history,
        ...overrides,
      });

      await expect(listInvestigations(validToken)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it("rejects responses exceeding the requested page size", async () => {
    respond({
      items: [
        summary,
        {
          ...summary,
          id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
        },
      ],
      limit: 1,
      offset: 0,
    });

    await expect(
      listInvestigations(validToken, {
        limit: 1,
      }),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("rejects duplicate investigation identifiers", async () => {
    respond({
      ...history,
      items: [
        summary,
        {
          ...summary,
          id: investigationId.toUpperCase(),
        },
      ],
    });

    await expect(listInvestigations(validToken)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([401, 403, 503])(
    "preserves sanitized HTTP errors with status %s",
    async (status) => {
      respond(
        {
          detail: "Sensitive backend information",
        },
        status,
      );

      await expect(listInvestigations(validToken)).rejects.toMatchObject({
        code: "http_error",
        status,
      });
    },
  );

  it("does not automatically retry network failures", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Sensitive network information"));

    await expect(listInvestigations(validToken)).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
