import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRemediationAttempt, getRemediationAttempt } from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "a".repeat(64);

const investigationId = "4a57e644-73de-40d4-9946-d3be5d7af6f0";

const attemptId = "b83dca31-5f1c-4c12-a2c8-712ae2983bcd";

const healthAction = {
  action: "check_service_health",
  target_service: "demo-api",
  reason: "Verify current service health.",
  evidence_ids: ["E1"],
};

const metricsAction = {
  action: "inspect_service_metrics",
  target_service: "demo-api",
  reason: "Inspect the elevated error rate.",
  evidence_ids: ["E3"],
};

const resetAction = {
  action: "reset_demo_fault",
  target_service: "demo-api",
  reason: "Restore normal sandbox operation.",
  evidence_ids: ["E3", "E5"],
};

const planned = {
  id: attemptId,
  investigation_id: investigationId,
  model_name: "openai/gpt-oss-20b",
  status: "planned",
  plan: {
    summary: "Inspect and recover the sandbox service.",
    actions: [healthAction, metricsAction, resetAction],
    limitations: ["Upstream dependency telemetry is unavailable."],
  },
  abstention: null,
  risk_level: "medium",
  changes_state: true,
  requires_approval: true,
  error_code: null,
  created_at: "2026-12-09T04:55:00Z",
};

const abstained = {
  ...planned,
  status: "abstained",
  plan: null,
  abstention: {
    summary: "No safe remediation can be proposed.",
    limitations: ["Insufficient operational evidence."],
  },
  risk_level: null,
  changes_state: null,
  requires_approval: null,
};

const failed = {
  ...abstained,
  status: "failed",
  abstention: null,
  error_code: "planning_failed",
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

describe("Remediation attempt creation", () => {
  it("creates a remediation attempt using an authenticated POST", async () => {
    const controller = new AbortController();

    respond({ attempt_id: attemptId }, 201);

    await expect(
      createRemediationAttempt(token, investigationId, controller.signal),
    ).resolves.toEqual({
      attempt_id: attemptId,
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe(
      `/api/investigations/${investigationId}/remediation-attempts`,
    );

    expect(options?.method).toBe("POST");
    expect(options?.body).toBeUndefined();
    expect(options?.cache).toBe("no-store");
    expect(options?.signal).toBe(controller.signal);

    expect(new Headers(options?.headers).get("Authorization")).toBe(
      `Bearer ${token}`,
    );
  });

  it("rejects invalid investigation identifiers", async () => {
    await expect(
      createRemediationAttempt(token, "invalid-id"),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([{}, { attempt_id: "invalid-id" }])(
    "rejects malformed creation responses: %j",
    async (body) => {
      respond(body, 201);

      await expect(
        createRemediationAttempt(token, investigationId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([401, 403, 404, 409, 503])(
    "preserves sanitized creation errors with status %s",
    async (status) => {
      respond({ detail: "Sensitive internal error" }, status);

      await expect(
        createRemediationAttempt(token, investigationId),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not automatically retry uncertain creation failures", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Connection interrupted"));

    await expect(
      createRemediationAttempt(token, investigationId),
    ).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("Remediation attempt retrieval", () => {
  it("retrieves a persisted approval-required remediation plan", async () => {
    const controller = new AbortController();

    respond(planned);

    await expect(
      getRemediationAttempt(token, attemptId, controller.signal),
    ).resolves.toEqual(planned);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe(`/api/remediation-attempts/${attemptId}`);

    expect(options?.method).toBe("GET");
    expect(options?.body).toBeUndefined();
    expect(options?.cache).toBe("no-store");
    expect(options?.signal).toBe(controller.signal);

    expect(new Headers(options?.headers).get("Authorization")).toBe(
      `Bearer ${token}`,
    );
  });

  it("accepts diagnostic-only remediation plans", async () => {
    const diagnosticPlan = {
      ...planned,
      plan: {
        ...planned.plan,
        actions: [
          healthAction,
          metricsAction,
          {
            action: "inspect_service_logs",
            target_service: "demo-api",
            reason: "Inspect recent application logs.",
            evidence_ids: ["E5"],
          },
        ],
        limitations: [],
      },
      risk_level: "low",
      changes_state: false,
      requires_approval: false,
    };

    respond(diagnosticPlan);

    await expect(getRemediationAttempt(token, attemptId)).resolves.toEqual(
      diagnosticPlan,
    );
  });

  it.each([abstained, failed])(
    "accepts persisted non-planned outcomes: $status",
    async (attempt) => {
      respond(attempt);

      await expect(getRemediationAttempt(token, attemptId)).resolves.toEqual(
        attempt,
      );
    },
  );

  it("rejects invalid attempt identifiers before retrieval", async () => {
    await expect(
      getRemediationAttempt(token, "invalid-id"),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects a response for a different remediation attempt", async () => {
    respond({
      ...planned,
      id: investigationId,
    });

    await expect(getRemediationAttempt(token, attemptId)).rejects.toMatchObject(
      {
        code: "invalid_response",
      },
    );
  });

  it("accepts equivalent UUID casing", async () => {
    respond(planned);

    await expect(
      getRemediationAttempt(token, attemptId.toUpperCase()),
    ).resolves.toEqual(planned);
  });

  it.each([
    { id: "invalid-id" },
    { investigation_id: "invalid-id" },
    { model_name: "" },
    { status: "unknown" },
    { created_at: "invalid-timestamp" },
    { created_at: "2026-12-09T04:55:00" },
    { plan: null },
    { abstention: abstained.abstention },
    { risk_level: null },
    { risk_level: "critical" },
    { changes_state: null },
    { requires_approval: null },
    { error_code: "unexpected_error" },
    { requires_approval: false },
    { changes_state: false },
    { risk_level: "low" },
    { risk_level: "high" },
  ])("rejects invalid planned outcome fields: %j", async (overrides) => {
    respond({
      ...planned,
      ...overrides,
    });

    await expect(getRemediationAttempt(token, attemptId)).rejects.toMatchObject(
      {
        code: "invalid_response",
      },
    );
  });

  it.each(
    [
      [],
      [
        {
          ...healthAction,
          action: "restart_arbitrary_service",
        },
      ],
      [
        {
          ...healthAction,
          target_service: "postgres",
        },
      ],
      [
        {
          ...healthAction,
          reason: "",
        },
      ],
      [
        {
          ...healthAction,
          evidence_ids: [],
        },
      ],
      [
        {
          ...healthAction,
          evidence_ids: ["invalid-evidence"],
        },
      ],
      [
        {
          ...healthAction,
          evidence_ids: ["E1", "E1"],
        },
      ],
      [healthAction, healthAction],
      [resetAction],
      [healthAction, resetAction],
      [metricsAction, resetAction],
      [resetAction, healthAction, metricsAction],
      [healthAction, resetAction, metricsAction],
      [
        {
          ...healthAction,
          command: "unexpected-command",
        },
      ],
    ].map((actions) => ({ actions })),
  )(
    "rejects unsupported or unsafe action sequences: %j",
    async ({ actions }) => {
      respond({
        ...planned,
        plan: {
          ...planned.plan,
          actions,
        },
      });

      await expect(
        getRemediationAttempt(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    { changes_state: false, requires_approval: false },
    { changes_state: true, requires_approval: true },
    { changes_state: true, requires_approval: false },
  ])(
    "rejects incompatible diagnostic plan classifications: %j",
    async (classification) => {
      respond({
        ...planned,
        plan: {
          ...planned.plan,
          actions: [healthAction, metricsAction],
        },
        risk_level: "medium",
        ...classification,
      });

      await expect(
        getRemediationAttempt(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    {
      ...abstained,
      abstention: null,
    },
    {
      ...abstained,
      abstention: {
        ...abstained.abstention,
        limitations: [],
      },
    },
    {
      ...abstained,
      plan: planned.plan,
    },
    {
      ...abstained,
      requires_approval: true,
    },
    {
      ...failed,
      error_code: null,
    },
    {
      ...failed,
      error_code: "",
    },
    {
      ...failed,
      abstention: abstained.abstention,
    },
    {
      ...failed,
      plan: planned.plan,
    },
  ])("rejects inconsistent non-planned outcomes: %j", async (attempt) => {
    respond(attempt);

    await expect(getRemediationAttempt(token, attemptId)).rejects.toMatchObject(
      {
        code: "invalid_response",
      },
    );
  });

  it.each([401, 403, 404, 503])(
    "preserves sanitized retrieval errors with status %s",
    async (status) => {
      respond({ detail: "Sensitive backend information" }, status);

      await expect(
        getRemediationAttempt(token, attemptId),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });
    },
  );

  it("does not retry failed retrieval requests automatically", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Network failure"));

    await expect(getRemediationAttempt(token, attemptId)).rejects.toMatchObject(
      {
        code: "network_error",
      },
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it.each([
    {
      changes_state: true,
      requires_approval: true,
    },
    {
      changes_state: false,
      requires_approval: true,
    },
  ])(
    "rejects incorrect state-change or approval flags on low-risk diagnostic plans: %j",
    async (classification) => {
      respond({
        ...planned,
        plan: {
          ...planned.plan,
          actions: [healthAction, metricsAction],
        },
        risk_level: "low",
        ...classification,
      });

      await expect(
        getRemediationAttempt(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it("accepts either order of prerequisite diagnostics before a reset", async () => {
    const reordered = {
      ...planned,
      plan: {
        ...planned.plan,
        actions: [metricsAction, healthAction, resetAction],
      },
    };

    respond(reordered);

    await expect(getRemediationAttempt(token, attemptId)).resolves.toEqual(
      reordered,
    );
  });
});
