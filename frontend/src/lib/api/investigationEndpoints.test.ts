import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import {
  createInvestigation,
  getInvestigation,
} from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "test-operator-token";

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const investigationId = "b83dca31-5f1c-4c12-a2c8-712ae2983bcd";

const investigation = {
  id: investigationId,
  incident_id: incidentId,
  model_name: "openai/gpt-oss-20b",
  status: "completed",
  incident_context: {
    incident_id: incidentId,
    service_name: "demo-api",
    incident_kind: "elevated_error_rate",
    severity: "critical",
    title: "demo-api: Elevated error rate",
    first_observed_at: "2026-12-08T06:09:38Z",
    last_observed_at: "2026-12-08T06:10:23Z",
  },
  report: {
    status: "completed",
    summary: "Elevated HTTP error rates were observed.",
    hypotheses: [
      {
        statement: "A downstream dependency may be unavailable.",
        confidence: "high",
        evidence_ids: ["E1", "E2"],
      },
    ],
    recommended_actions: [
      "Inspect dependency availability.",
    ],
    limitations: [
      "Dependency internals are not directly observable.",
    ],
  },
  evidence: [
    {
      evidence_id: "E1",
      source: "prometheus",
      observed_at: "2026-12-08T06:09:38Z",
      summary: "HTTP error rate exceeded 50 percent.",
    },
    {
      evidence_id: "E2",
      source: "loki",
      observed_at: "2026-12-08T06:09:38Z",
      summary: "HTTP 503 responses were recorded.",
    },
  ],
  tool_calls_used: 2,
  error_code: null,
  error_stage: null,
  created_at: "2026-12-08T06:11:00Z",
};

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

describe("Investigation creation endpoint", () => {
  it("creates an authenticated investigation without a request body", async () => {
    const controller = new AbortController();

    const payload = {
      investigation_id: investigationId,
    };

    fetchMock.mockResolvedValueOnce(
      jsonResponse(payload, 201),
    );

    await expect(
      createInvestigation(
        token,
        incidentId,
        controller.signal,
      ),
    ).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/incidents/${incidentId}/investigations`,
      expect.objectContaining({
        method: "POST",
        signal: controller.signal,
        cache: "no-store",
      }),
    );

    const [, options] = fetchMock.mock.calls[0];

    expect(
      new Headers(options?.headers).get("Authorization"),
    ).toBe(`Bearer ${token}`);

    expect(options?.body).toBeUndefined();
  });

  it("rejects malformed incident identifiers", async () => {
    await expect(
      createInvestigation(token, "invalid-id"),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    {},
    { investigation_id: "invalid-id" },
  ])("rejects malformed creation responses: %j", async (payload) => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(payload, 201),
    );

    await expect(
      createInvestigation(token, incidentId),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([401, 403, 404, 409, 503])(
    "preserves HTTP %i creation failures",
    async (status) => {
      fetchMock.mockResolvedValueOnce(
        jsonResponse(
          { detail: "Request failed" },
          status,
        ),
      );

      await expect(
        createInvestigation(token, incidentId),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not automatically retry an uncertain creation request", async () => {
    fetchMock.mockRejectedValueOnce(
      new TypeError("Network failure"),
    );

    await expect(
      createInvestigation(token, incidentId),
    ).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("Investigation retrieval endpoint", () => {
  it("retrieves a completed investigation with supporting evidence", async () => {
    const controller = new AbortController();

    fetchMock.mockResolvedValueOnce(
      jsonResponse(investigation),
    );

    await expect(
      getInvestigation(
        token,
        investigationId,
        controller.signal,
      ),
    ).resolves.toEqual(investigation);

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/investigations/${investigationId}`,
      expect.objectContaining({
        method: "GET",
        signal: controller.signal,
        cache: "no-store",
      }),
    );

    const [, options] = fetchMock.mock.calls[0];

    expect(
      new Headers(options?.headers).get("Authorization"),
    ).toBe(`Bearer ${token}`);
  });

  it("accepts investigations with insufficient evidence", async () => {
    const payload = {
      ...investigation,
      status: "insufficient_evidence",
      evidence: [],
      report: {
        status: "insufficient_evidence",
        summary: "Insufficient operational evidence.",
        hypotheses: [],
        recommended_actions: [],
        limitations: [
          "Relevant telemetry was unavailable.",
        ],
      },
    };

    fetchMock.mockResolvedValueOnce(
      jsonResponse(payload),
    );

    await expect(
      getInvestigation(token, investigationId),
    ).resolves.toEqual(payload);
  });

  it("accepts a persisted investigation failure", async () => {
    const payload = {
      ...investigation,
      status: "failed",
      report: null,
      evidence: [],
      tool_calls_used: null,
      error_code: "llm_error",
      error_stage: "synthesis",
    };

    fetchMock.mockResolvedValueOnce(
      jsonResponse(payload),
    );

    await expect(
      getInvestigation(token, investigationId),
    ).resolves.toEqual(payload);
  });

  it("preserves optional fault binding metadata", async () => {
    const payload = {
      ...investigation,
      incident_context: {
        ...investigation.incident_context,
        fault_state: {
          instance_id: "c83dca31-5f1c-4c12-a2c8-712ae2983bcd",
          generation: 1,
          mode: "dependency_failure",
          changed_at: "2026-12-08T06:09:25Z",
        },
      },
    };

    fetchMock.mockResolvedValueOnce(
      jsonResponse(payload),
    );

    await expect(
      getInvestigation(token, investigationId),
    ).resolves.toEqual(payload);
  });

  it("rejects malformed investigation identifiers", async () => {
    await expect(
      getInvestigation(token, "invalid-id"),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects a response belonging to a different investigation", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        ...investigation,
        id: incidentId,
      }),
    );

    await expect(
      getInvestigation(token, investigationId),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([
    {
      status: "unknown",
    },
    {
      id: "invalid-id",
    },
    {
      created_at: "invalid-timestamp",
    },
    {
      tool_calls_used: -1,
    },
    {
      tool_calls_used: 3,
    },
    {
      tool_calls_used: 1.5,
    },
    {
      tool_calls_used: null,
    },
    {
      error_code: "unexpected_error",
    },
    {
      report: null,
    },
    {
      evidence: [],
    },
    {
      status: "failed",
    },
    {
      incident_context: {
        ...investigation.incident_context,
        incident_id: investigationId,
      },
    },
    {
      incident_context: {
        ...investigation.incident_context,
        first_observed_at: "2026-12-08T06:12:00Z",
      },
    },
    {
      incident_context: {
        ...investigation.incident_context,
        incident_kind: "unknown",
      },
    },
    {
      report: {
        ...investigation.report,
        hypotheses: [],
      },
    },
    {
      report: {
        ...investigation.report,
        status: "insufficient_evidence",
      },
    },
    {
      report: {
        ...investigation.report,
        hypotheses: [
          {
            ...investigation.report.hypotheses[0],
            confidence: "certain",
          },
        ],
      },
    },
    {
      report: {
        ...investigation.report,
        hypotheses: [
          {
            ...investigation.report.hypotheses[0],
            evidence_ids: ["E99"],
          },
        ],
      },
    },
    {
      evidence: [
        ...investigation.evidence,
        investigation.evidence[0],
      ],
    },
    {
      evidence: [
        {
          ...investigation.evidence[0],
          source: "unknown",
        },
        investigation.evidence[1],
      ],
    },
    {
      status: "insufficient_evidence",
      report: {
        ...investigation.report,
        status: "insufficient_evidence",
        hypotheses: [],
        limitations: [],
      },
    },
  ])("rejects malformed investigation data: %j", async (overrides) => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        ...investigation,
        ...overrides,
      }),
    );

    await expect(
      getInvestigation(token, investigationId),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([401, 403, 404, 503])(
    "preserves HTTP %i retrieval failures",
    async (status) => {
      fetchMock.mockResolvedValueOnce(
        jsonResponse(
          { detail: "Request failed" },
          status,
        ),
      );

      await expect(
        getInvestigation(token, investigationId),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });
    },
  );
});