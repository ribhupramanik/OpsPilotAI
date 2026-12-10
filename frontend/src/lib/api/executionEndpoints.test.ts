import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createRemediationExecution,
  getRemediationExecution,
  getRemediationExecutionForAttempt,
  getRemediationRecoveryAttempts,
  reconcileRemediationRecovery,
} from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "a".repeat(64);

const attemptId = "7c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const executionId = "9c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const approvalId = "8c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const fingerprint = "b".repeat(64);

const executionRequest = {
  review_fingerprint: fingerprint,
};

const createdAt = "2026-12-10T05:30:00Z";

const startedAt = "2026-12-10T05:30:01Z";

const finishedAt = "2026-12-10T05:30:03Z";

const pendingExecution = {
  id: executionId,
  remediation_attempt_id: attemptId,
  approval_id: null,
  operator_id: "local-operator",
  status: "pending",
  plan_snapshot: {
    summary: "Inspect operational service health.",
    actions: [
      {
        action: "check_service_health",
        target_service: "demo-api",
        reason: "Verify current service availability.",
        evidence_ids: ["E1"],
      },
    ],
    limitations: [],
  },
  changes_state: false,
  requires_approval: false,
  action_results: [],
  verification_result: null,
  error_code: null,
  created_at: createdAt,
  started_at: null,
  acknowledgement_received_at: null,
  finished_at: null,
};

const succeededExecution = {
  ...pendingExecution,
  status: "succeeded",
  action_results: [
    {
      action: "check_service_health",
      status: "succeeded",
      details: {
        service_name: "demo-api",
        health_endpoint_ok: true,
        http_status: 200,
      },
    },
  ],
  started_at: startedAt,
  finished_at: finishedAt,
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

describe("Remediation execution creation API", () => {
  it("creates an authenticated fingerprint-bound execution", async () => {
    const controller = new AbortController();

    respond(
      {
        execution_id: executionId,
      },
      201,
    );

    await expect(
      createRemediationExecution(
        token,
        attemptId,
        executionRequest,
        controller.signal,
      ),
    ).resolves.toEqual({
      execution_id: executionId,
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe(`/api/remediation-attempts/${attemptId}/executions`);

    expect(options?.method).toBe("POST");

    expect(options?.cache).toBe("no-store");

    expect(options?.signal).toBe(controller.signal);

    expect(JSON.parse(options?.body as string)).toEqual(executionRequest);

    const headers = new Headers(options?.headers);

    expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

    expect(headers.get("Content-Type")).toBe("application/json");
  });

  it("rejects invalid remediation identifiers before execution submission", async () => {
    await expect(
      createRemediationExecution(token, "invalid-id", executionRequest),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    { review_fingerprint: undefined },
    { review_fingerprint: null },
    { review_fingerprint: "b".repeat(63) },
    { review_fingerprint: "b".repeat(65) },
    { review_fingerprint: "B".repeat(64) },
    { review_fingerprint: "g".repeat(64) },
    { review_fingerprint: 123 },
    { operator_id: "another-operator" },
    { approval_id: approvalId },
    { fingerprint_version: 1 },
    { changes_state: true },
  ])(
    "rejects malformed or unauthorized execution fields: %j",
    async (overrides) => {
      const request = {
        ...executionRequest,
        ...overrides,
      };

      await expect(
        createRemediationExecution(
          token,
          attemptId,
          request as Parameters<typeof createRemediationExecution>[2],
        ),
      ).rejects.toMatchObject({
        code: "invalid_request",
      });

      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it.each([
    {},
    { execution_id: "invalid-id" },
    { execution_id: null },
    { approval_id: approvalId },
  ])("rejects malformed execution creation responses: %j", async (response) => {
    respond(response, 201);

    await expect(
      createRemediationExecution(token, attemptId, executionRequest),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it.each([401, 403, 404, 409, 422, 500, 503])(
    "preserves sanitized execution submission errors without retrying: %s",
    async (status) => {
      respond(
        {
          detail: "Sensitive internal execution information",
        },
        status,
      );

      await expect(
        createRemediationExecution(token, attemptId, executionRequest),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
        message: "API request failed: http_error",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not repeat an execution request with an uncertain network outcome", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Connection interrupted"));

    await expect(
      createRemediationExecution(token, attemptId, executionRequest),
    ).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("preserves execution request cancellation without retrying", async () => {
    const controller = new AbortController();

    const cancellation = new DOMException(
      "Execution request cancelled",
      "AbortError",
    );

    fetchMock.mockImplementationOnce(async () => {
      controller.abort();

      throw cancellation;
    });

    await expect(
      createRemediationExecution(
        token,
        attemptId,
        executionRequest,
        controller.signal,
      ),
    ).rejects.toBe(cancellation);

    expect(controller.signal.aborted).toBe(true);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});

describe.each([
  {
    name: "execution identifier",
    retrieve: getRemediationExecution,
    identifier: executionId,
    identifierField: "id",
    path: `/api/executions/${executionId}`,
  },
  {
    name: "remediation attempt identifier",
    retrieve: getRemediationExecutionForAttempt,
    identifier: attemptId,
    identifierField: "remediation_attempt_id",
    path: `/api/remediation-attempts/${attemptId}/execution`,
  },
])(
  "Remediation execution retrieval by $name",
  ({ retrieve, identifier, identifierField, path }) => {
    it("retrieves an authenticated persisted execution", async () => {
      const controller = new AbortController();

      respond(pendingExecution);

      await expect(
        retrieve(token, identifier, controller.signal),
      ).resolves.toEqual(pendingExecution);

      expect(fetchMock).toHaveBeenCalledTimes(1);

      const [url, options] = fetchMock.mock.calls[0];

      expect(url).toBe(path);

      expect(options?.method).toBe("GET");

      expect(options?.cache).toBe("no-store");

      expect(options?.body).toBeUndefined();

      expect(options?.signal).toBe(controller.signal);

      const headers = new Headers(options?.headers);

      expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

      expect(headers.get("Content-Type")).toBeNull();
    });

    it("preserves completed diagnostic execution results", async () => {
      respond(succeededExecution);

      await expect(retrieve(token, identifier)).resolves.toEqual(
        succeededExecution,
      );

      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("accepts equivalent identifier casing", async () => {
      respond(pendingExecution);

      await expect(retrieve(token, identifier.toUpperCase())).resolves.toEqual(
        pendingExecution,
      );

      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("rejects invalid identifiers before retrieval", async () => {
      await expect(retrieve(token, "invalid-id")).rejects.toMatchObject({
        code: "invalid_request",
      });

      expect(fetchMock).not.toHaveBeenCalled();
    });

    it("rejects a persisted record with a mismatched identifier", async () => {
      respond({
        ...pendingExecution,
        [identifierField]: "00000000-0000-4000-8000-000000000001",
      });

      await expect(retrieve(token, identifier)).rejects.toMatchObject({
        code: "invalid_response",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it.each([
      { id: undefined },
      { remediation_attempt_id: "invalid-id" },
      { approval_id: "invalid-id" },
      { operator_id: "   " },
      { status: "unknown" },
      { plan_snapshot: [] },
      { changes_state: "false" },
      { requires_approval: "false" },
      { action_results: {} },
      { action_results: [null] },
      { verification_result: [] },
      { created_at: "invalid-timestamp" },
    ])(
      "rejects malformed persisted execution fields: %j",
      async (overrides) => {
        respond({
          ...pendingExecution,
          ...overrides,
        });

        await expect(retrieve(token, identifier)).rejects.toMatchObject({
          code: "invalid_response",
        });

        expect(fetchMock).toHaveBeenCalledTimes(1);
      },
    );

    it.each([401, 403, 404, 503])(
      "preserves sanitized retrieval errors: %s",
      async (status) => {
        respond(
          {
            detail: "Sensitive internal execution data",
          },
          status,
        );

        await expect(retrieve(token, identifier)).rejects.toMatchObject({
          code: "http_error",
          status,
          message: "API request failed: http_error",
        });

        expect(fetchMock).toHaveBeenCalledTimes(1);
      },
    );

    it("sanitizes retrieval network failures without retrying", async () => {
      fetchMock.mockRejectedValueOnce(
        new Error("Sensitive internal network information"),
      );

      await expect(retrieve(token, identifier)).rejects.toMatchObject({
        code: "network_error",
        message: "API request failed: network_error",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("preserves retrieval cancellation", async () => {
      const controller = new AbortController();

      const cancellation = new DOMException(
        "Execution retrieval cancelled",
        "AbortError",
      );

      fetchMock.mockImplementationOnce(async () => {
        controller.abort();

        throw cancellation;
      });

      await expect(retrieve(token, identifier, controller.signal)).rejects.toBe(
        cancellation,
      );

      expect(controller.signal.aborted).toBe(true);

      expect(fetchMock).toHaveBeenCalledTimes(1);

      expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
    });
  },
);

describe("Persisted execution consistency", () => {
  const runningExecution = {
    ...pendingExecution,
    status: "running",
    started_at: startedAt,
  };

  const failedExecution = {
    ...runningExecution,
    status: "failed",
    finished_at: finishedAt,
    error_code: "diagnostic_failed",
  };

  const blockedBeforeStart = {
    ...pendingExecution,
    status: "blocked",
    finished_at: finishedAt,
    error_code: "execution_blocked",
  };

  const blockedAfterStart = {
    ...blockedBeforeStart,
    started_at: startedAt,
  };

  const indeterminateExecution = {
    ...runningExecution,
    status: "indeterminate",
    finished_at: finishedAt,
    error_code: "execution_indeterminate",
  };

  const approvalRequiredExecution = {
    ...pendingExecution,
    approval_id: approvalId,
    changes_state: true,
    requires_approval: true,
    plan_snapshot: {
      ...pendingExecution.plan_snapshot,
      actions: [
        ...pendingExecution.plan_snapshot.actions,
        {
          action: "inspect_service_metrics",
          target_service: "demo-api",
          reason: "Inspect operational service metrics.",
          evidence_ids: ["E1"],
        },
        {
          action: "reset_demo_fault",
          target_service: "demo-api",
          reason: "Recover the sandbox service.",
          evidence_ids: ["E1"],
        },
      ],
    },
  };

  const healthResult = succeededExecution.action_results[0];

  const metricsResult = {
    action: "inspect_service_metrics",
    status: "succeeded",
    details: {
      service_name: "demo-api",
      evaluation_time: startedAt,
      collection_status: "available",
      availability: 1,
      request_rate: 5,
      error_rate_percent: 100,
      p95_latency_seconds: 0.2,
      unavailable: {},
    },
  };

  const faultBefore = {
    instance_id: "ac83da31-5f1c-4c12-a2c8-712ae2983bcd",
    generation: 3,
    mode: "error_rate",
    changed_at: "2026-12-10T05:29:00Z",
  };

  const faultAfter = {
    ...faultBefore,
    generation: 4,
    mode: "normal",
    changed_at: "2026-12-10T05:30:02Z",
  };

  const resetResult = {
    action: "reset_demo_fault",
    status: "succeeded",
    details: {
      service_name: "demo-api",
      before: faultBefore,
      after: faultAfter,
    },
  };

  const acknowledgedAt = "2026-12-10T05:30:02Z";

  const pendingRecoveryExecution = {
    ...approvalRequiredExecution,
    status: "pending_recovery",
    started_at: startedAt,
    acknowledgement_received_at: acknowledgedAt,
    action_results: [healthResult, metricsResult, resetResult],
  };

  it.each([
    ["pending", pendingExecution],
    ["running", runningExecution],
    ["succeeded", succeededExecution],
    ["failed", failedExecution],
    ["blocked before starting", blockedBeforeStart],
    ["blocked after starting", blockedAfterStart],
    ["indeterminate", indeterminateExecution],
    ["approval-required pending", approvalRequiredExecution],
    ["pending recovery", pendingRecoveryExecution],
    [
      "equal execution timestamps",
      {
        ...succeededExecution,
        started_at: createdAt,
        finished_at: createdAt,
      },
    ],
  ] as const)(
    "accepts valid execution lifecycle metadata: %s",
    async (_scenario, execution) => {
      respond(execution);

      await expect(
        getRemediationExecution(token, executionId),
      ).resolves.toEqual(execution);

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    [
      "pending execution with start timestamp",
      {
        ...pendingExecution,
        started_at: startedAt,
      },
    ],
    [
      "pending execution with finish timestamp",
      {
        ...pendingExecution,
        finished_at: finishedAt,
      },
    ],
    [
      "running execution without start timestamp",
      {
        ...runningExecution,
        started_at: null,
      },
    ],
    [
      "running execution with finish timestamp",
      {
        ...runningExecution,
        finished_at: finishedAt,
      },
    ],
    [
      "pending recovery without start timestamp",
      {
        ...pendingRecoveryExecution,
        started_at: null,
      },
    ],
    [
      "pending recovery with finish timestamp",
      {
        ...pendingRecoveryExecution,
        finished_at: finishedAt,
      },
    ],
    [
      "successful execution without start timestamp",
      {
        ...succeededExecution,
        started_at: null,
      },
    ],
    [
      "successful execution without finish timestamp",
      {
        ...succeededExecution,
        finished_at: null,
      },
    ],
    [
      "failed execution without start timestamp",
      {
        ...failedExecution,
        started_at: null,
      },
    ],
    [
      "failed execution without finish timestamp",
      {
        ...failedExecution,
        finished_at: null,
      },
    ],
    [
      "indeterminate execution without start timestamp",
      {
        ...indeterminateExecution,
        started_at: null,
      },
    ],
    [
      "indeterminate execution without finish timestamp",
      {
        ...indeterminateExecution,
        finished_at: null,
      },
    ],
    [
      "blocked execution without finish timestamp",
      {
        ...blockedBeforeStart,
        finished_at: null,
      },
    ],
    [
      "execution starting before creation",
      {
        ...runningExecution,
        started_at: "2026-12-10T05:29:59Z",
      },
    ],
    [
      "execution finishing before creation",
      {
        ...blockedBeforeStart,
        finished_at: "2026-12-10T05:29:59Z",
      },
    ],
    [
      "execution finishing before starting",
      {
        ...succeededExecution,
        started_at: finishedAt,
        finished_at: startedAt,
      },
    ],
    [
      "pending execution with terminal error",
      {
        ...pendingExecution,
        error_code: "unexpected_error",
      },
    ],
    [
      "running execution with terminal error",
      {
        ...runningExecution,
        error_code: "unexpected_error",
      },
    ],
    [
      "pending recovery with terminal error",
      {
        ...pendingRecoveryExecution,
        error_code: "unexpected_error",
      },
    ],
    [
      "successful execution with terminal error",
      {
        ...succeededExecution,
        error_code: "unexpected_error",
      },
    ],
    [
      "failed execution without error code",
      {
        ...failedExecution,
        error_code: null,
      },
    ],
    [
      "blocked execution without error code",
      {
        ...blockedBeforeStart,
        error_code: null,
      },
    ],
    [
      "indeterminate execution without error code",
      {
        ...indeterminateExecution,
        error_code: null,
      },
    ],
    [
      "state-changing execution without approval requirement",
      {
        ...approvalRequiredExecution,
        requires_approval: false,
        approval_id: null,
      },
    ],
    [
      "approval-required execution without approval identifier",
      {
        ...approvalRequiredExecution,
        approval_id: null,
      },
    ],
    [
      "execution containing an unnecessary approval identifier",
      {
        ...pendingExecution,
        approval_id: approvalId,
      },
    ],
    [
      "pending execution containing action results",
      {
        ...pendingExecution,
        action_results: succeededExecution.action_results,
      },
    ],
    [
      "pending execution containing verification results",
      {
        ...pendingExecution,
        verification_result: {
          status: "verified",
        },
      },
    ],
  ] as const)(
    "rejects inconsistent execution lifecycle metadata: %s",
    async (_scenario, execution) => {
      respond(execution);

      await expect(
        getRemediationExecution(token, executionId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );
  const failedHealthResult = {
    action: "check_service_health",
    status: "failed",
    error_code: "health_http_error",
    details: {
      service_name: "demo-api",
      health_endpoint_ok: false,
      http_status: 503,
    },
  };

  const verifiedRecovery = {
    status: "verified",
    evidence: {
      fault: faultAfter,
      evaluation_time: "2026-12-10T05:31:30Z",
      scraped_at: "2026-12-10T05:31:29Z",
      target_instance: "demo-api:8000",
      minimum_sample_count: 5,
      health_endpoint_ok: true,
      availability: 1,
      request_rate: 5,
      error_rate_percent: 0,
      p95_latency_seconds: 0.1,
    },
  };

  const recoveredExecution = {
    ...pendingRecoveryExecution,
    status: "succeeded",
    finished_at: "2026-12-10T05:32:00Z",
    verification_result: verifiedRecovery,
  };

  it.each([
    [
      "running execution with completed diagnostics",
      {
        ...approvalRequiredExecution,
        status: "running",
        started_at: startedAt,
        action_results: [healthResult, metricsResult],
      },
    ],
    [
      "running execution with a persisted failed action",
      {
        ...runningExecution,
        action_results: [failedHealthResult],
      },
    ],
    [
      "failed execution with a failed diagnostic",
      {
        ...failedExecution,
        action_results: [failedHealthResult],
        error_code: failedHealthResult.error_code,
      },
    ],
    [
      "indeterminate execution after acknowledgement",
      {
        ...pendingRecoveryExecution,
        status: "indeterminate",
        finished_at: finishedAt,
        error_code: "recovery_outcome_unknown",
      },
    ],
    ["successful independently verified recovery", recoveredExecution],
  ] as const)(
    "accepts valid execution action and recovery context: %s",
    async (_scenario, execution) => {
      respond(execution);

      await expect(
        getRemediationExecution(token, executionId),
      ).resolves.toEqual(execution);

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    [
      "pending recovery without acknowledgement",
      {
        ...pendingRecoveryExecution,
        acknowledgement_received_at: null,
      },
    ],
    [
      "pending recovery containing verification evidence",
      {
        ...pendingRecoveryExecution,
        verification_result: verifiedRecovery,
      },
    ],
    [
      "pending execution with acknowledgement",
      {
        ...approvalRequiredExecution,
        acknowledgement_received_at: acknowledgedAt,
      },
    ],
    [
      "running execution with acknowledgement",
      {
        ...approvalRequiredExecution,
        status: "running",
        started_at: startedAt,
        acknowledgement_received_at: acknowledgedAt,
      },
    ],
    [
      "failed execution with acknowledgement",
      {
        ...pendingRecoveryExecution,
        status: "failed",
        finished_at: finishedAt,
        error_code: "execution_failed",
      },
    ],
    [
      "blocked execution with acknowledgement",
      {
        ...pendingRecoveryExecution,
        status: "blocked",
        finished_at: finishedAt,
        error_code: "execution_blocked",
      },
    ],
    [
      "diagnostic execution with reset acknowledgement",
      {
        ...succeededExecution,
        acknowledgement_received_at: acknowledgedAt,
      },
    ],
    [
      "acknowledgement preceding execution start",
      {
        ...pendingRecoveryExecution,
        acknowledgement_received_at: createdAt,
      },
    ],
    [
      "execution finishing before acknowledgement",
      {
        ...recoveredExecution,
        finished_at: startedAt,
      },
    ],
    [
      "empty plan snapshot",
      {
        ...pendingExecution,
        plan_snapshot: {},
      },
    ],
    [
      "unsupported planned action",
      {
        ...pendingExecution,
        plan_snapshot: {
          ...pendingExecution.plan_snapshot,
          actions: [
            {
              ...pendingExecution.plan_snapshot.actions[0],
              action: "restart_production_server",
            },
          ],
        },
      },
    ],
    [
      "reset plan classified as diagnostic-only",
      {
        ...approvalRequiredExecution,
        changes_state: false,
        requires_approval: false,
        approval_id: null,
      },
    ],
    [
      "diagnostic plan classified as state-changing",
      {
        ...pendingExecution,
        changes_state: true,
        requires_approval: true,
        approval_id: approvalId,
      },
    ],
    [
      "action result missing action identifier",
      {
        ...succeededExecution,
        action_results: [
          {
            status: "succeeded",
            details: {},
          },
        ],
      },
    ],
    [
      "action result with nonterminal status",
      {
        ...runningExecution,
        action_results: [
          {
            ...healthResult,
            status: "running",
          },
        ],
      },
    ],
    [
      "action result with mismatched planned action",
      {
        ...succeededExecution,
        action_results: [metricsResult],
      },
    ],
    [
      "action results exceeding plan length",
      {
        ...succeededExecution,
        action_results: [healthResult, healthResult],
      },
    ],
    [
      "execution continuing after a failed action",
      {
        ...approvalRequiredExecution,
        status: "running",
        started_at: startedAt,
        action_results: [failedHealthResult, metricsResult],
      },
    ],
    [
      "successful action containing an error code",
      {
        ...succeededExecution,
        action_results: [
          {
            ...healthResult,
            error_code: "unexpected_error",
          },
        ],
      },
    ],
    [
      "failed action without error code",
      {
        ...runningExecution,
        action_results: [
          {
            ...healthResult,
            status: "failed",
          },
        ],
      },
    ],
    [
      "successful execution with incomplete results",
      {
        ...succeededExecution,
        action_results: [],
      },
    ],
    [
      "successful execution containing a failed action",
      {
        ...succeededExecution,
        action_results: [failedHealthResult],
      },
    ],
    [
      "pending recovery without reset action result",
      {
        ...pendingRecoveryExecution,
        action_results: [healthResult, metricsResult],
      },
    ],
    [
      "successful reset without persisted acknowledgement",
      {
        ...pendingRecoveryExecution,
        status: "running",
        acknowledgement_received_at: null,
      },
    ],
    [
      "successful state-changing execution without verification",
      {
        ...recoveredExecution,
        verification_result: null,
      },
    ],
  ] as const)(
    "rejects inconsistent execution action and recovery context: %s",
    async (_scenario, execution) => {
      respond(execution);

      await expect(
        getRemediationExecution(token, executionId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );
});

describe("Remediation recovery history API", () => {
  const recoveryAttempt = {
    execution_id: executionId,
    attempt_number: 1,
    status: "running",
    started_at: "2026-12-10T05:31:30Z",
    lease_expires_at: "2026-12-10T05:32:30Z",
    finished_at: null,
    error_code: null,
  };

  const successfulAttempt = {
    ...recoveryAttempt,
    status: "succeeded",
    finished_at: "2026-12-10T05:31:35Z",
  };

  const retryAttempt = {
    ...recoveryAttempt,
    status: "retry",
    finished_at: "2026-12-10T05:31:35Z",
    error_code: "recovery_error_rate_elevated",
  };

  const secondAttempt = {
    ...recoveryAttempt,
    attempt_number: 2,
    started_at: "2026-12-10T05:32:05Z",
    lease_expires_at: "2026-12-10T05:33:05Z",
  };

  it("retrieves authenticated recovery history", async () => {
    const controller = new AbortController();

    respond([recoveryAttempt]);

    await expect(
      getRemediationRecoveryAttempts(token, executionId, controller.signal),
    ).resolves.toEqual([recoveryAttempt]);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe(`/api/executions/${executionId}/recovery-attempts`);

    expect(options?.method).toBe("GET");
    expect(options?.cache).toBe("no-store");
    expect(options?.body).toBeUndefined();
    expect(options?.signal).toBe(controller.signal);

    const headers = new Headers(options?.headers);

    expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

    expect(headers.get("Content-Type")).toBeNull();
  });

  it("accepts an empty recovery history", async () => {
    respond([]);

    await expect(
      getRemediationRecoveryAttempts(token, executionId),
    ).resolves.toEqual([]);
  });

  it("accepts equivalent execution identifier casing", async () => {
    respond([recoveryAttempt]);

    await expect(
      getRemediationRecoveryAttempts(token, executionId.toUpperCase()),
    ).resolves.toEqual([recoveryAttempt]);
  });

  it.each([
    recoveryAttempt,
    successfulAttempt,
    retryAttempt,
    {
      ...retryAttempt,
      status: "indeterminate",
      error_code: "recovery_fault_state_changed",
    },
    {
      ...retryAttempt,
      status: "manual_review",
      error_code: "unclassified_recovery_failure",
    },
    {
      ...retryAttempt,
      status: "interrupted",
      finished_at: recoveryAttempt.lease_expires_at,
      error_code: "recovery_attempt_interrupted",
    },
  ])(
    "preserves persisted recovery attempt status: $status",
    async (attempt) => {
      respond([attempt]);

      await expect(
        getRemediationRecoveryAttempts(token, executionId),
      ).resolves.toEqual([attempt]);
    },
  );

  it("preserves ordered recovery attempts after a retry", async () => {
    const history = [retryAttempt, secondAttempt];

    respond(history);

    await expect(
      getRemediationRecoveryAttempts(token, executionId),
    ).resolves.toEqual(history);
  });

  it("preserves ordered recovery attempts after an interruption", async () => {
    const history = [
      {
        ...retryAttempt,
        status: "interrupted",
        finished_at: recoveryAttempt.lease_expires_at,
        error_code: "recovery_attempt_interrupted",
      },
      {
        ...secondAttempt,
        started_at: "2026-12-10T05:33:00Z",
        lease_expires_at: "2026-12-10T05:34:00Z",
      },
    ];

    respond(history);

    await expect(
      getRemediationRecoveryAttempts(token, executionId),
    ).resolves.toEqual(history);
  });

  it.each([
    {},
    null,
    [null],
    [{ ...recoveryAttempt, execution_id: "invalid-id" }],
    [{ ...recoveryAttempt, execution_id: attemptId }],
    [{ ...recoveryAttempt, attempt_number: 0 }],
    [{ ...recoveryAttempt, attempt_number: 6 }],
    [{ ...recoveryAttempt, attempt_number: 1.5 }],
    [{ ...recoveryAttempt, attempt_number: "1" }],
    [{ ...recoveryAttempt, status: "unknown" }],
    [{ ...recoveryAttempt, started_at: "invalid-date" }],
    [{ ...recoveryAttempt, lease_expires_at: null }],
    [{ ...recoveryAttempt, finished_at: undefined }],
    [{ ...recoveryAttempt, error_code: undefined }],
    [
      {
        ...recoveryAttempt,
        lease_expires_at: recoveryAttempt.started_at,
      },
    ],
    [
      {
        ...recoveryAttempt,
        lease_expires_at: "2026-12-10T05:31:29Z",
      },
    ],
    [
      {
        ...recoveryAttempt,
        finished_at: "2026-12-10T05:31:35Z",
      },
    ],
    [
      {
        ...recoveryAttempt,
        error_code: "unexpected_error",
      },
    ],
    [{ ...successfulAttempt, finished_at: null }],
    [
      {
        ...successfulAttempt,
        finished_at: "2026-12-10T05:31:29Z",
      },
    ],
    [
      {
        ...successfulAttempt,
        error_code: "unexpected_error",
      },
    ],
    [{ ...retryAttempt, error_code: null }],
    [{ ...retryAttempt, error_code: "" }],
    [{ ...retryAttempt, error_code: "INVALID ERROR" }],
    [{ ...retryAttempt, error_code: "a".repeat(51) }],
  ])("rejects invalid recovery attempt responses: %j", async (response) => {
    respond(response);

    await expect(
      getRemediationRecoveryAttempts(token, executionId),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["history starting at attempt two", [secondAttempt]],
    ["duplicate attempt numbers", [retryAttempt, retryAttempt]],
    [
      "nonconsecutive attempt numbers",
      [
        retryAttempt,
        {
          ...secondAttempt,
          attempt_number: 3,
        },
      ],
    ],
    ["out-of-order attempt numbers", [secondAttempt, retryAttempt]],
    ["multiple running attempts", [recoveryAttempt, secondAttempt]],
    [
      "attempt following successful recovery",
      [successfulAttempt, secondAttempt],
    ],
    [
      "attempt following indeterminate recovery",
      [
        {
          ...retryAttempt,
          status: "indeterminate",
          error_code: "recovery_fault_state_changed",
        },
        secondAttempt,
      ],
    ],
    [
      "attempt following manual review",
      [
        {
          ...retryAttempt,
          status: "manual_review",
          error_code: "unclassified_recovery_failure",
        },
        secondAttempt,
      ],
    ],
    [
      "overlapping recovery attempts",
      [
        retryAttempt,
        {
          ...secondAttempt,
          started_at: "2026-12-10T05:31:34Z",
        },
      ],
    ],
  ] as const)(
    "rejects inconsistent recovery history: %s",
    async (_scenario, history) => {
      respond(history);

      await expect(
        getRemediationRecoveryAttempts(token, executionId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );
});

describe("Remediation recovery reconciliation API", () => {
  const reconciliationResults = [
    "waiting_for_window",
    "waiting_for_retry",
    "in_progress",
    "interrupted",
    "retry",
    "succeeded",
    "indeterminate",
    "manual_review",
  ] as const;

  it.each(reconciliationResults)(
    "preserves authenticated reconciliation outcome: %s",
    async (result) => {
      const controller = new AbortController();

      const response = {
        execution_id: executionId,
        result,
      };

      respond(response);

      await expect(
        reconcileRemediationRecovery(token, executionId, controller.signal),
      ).resolves.toEqual(response);

      expect(fetchMock).toHaveBeenCalledTimes(1);

      const [url, options] = fetchMock.mock.calls[0];

      expect(url).toBe(`/api/executions/${executionId}/recovery/reconcile`);

      expect(options?.method).toBe("POST");
      expect(options?.cache).toBe("no-store");
      expect(options?.signal).toBe(controller.signal);
      expect(options?.body).toBeUndefined();

      const headers = new Headers(options?.headers);

      expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

      expect(headers.get("Content-Type")).toBeNull();
    },
  );

  it("accepts equivalent execution identifier casing", async () => {
    const response = {
      execution_id: executionId,
      result: "waiting_for_window",
    };

    respond(response);

    await expect(
      reconcileRemediationRecovery(token, executionId.toUpperCase()),
    ).resolves.toEqual(response);
  });

  it.each([
    {},
    {
      execution_id: "invalid-id",
      result: "succeeded",
    },
    {
      execution_id: attemptId,
      result: "succeeded",
    },
    {
      execution_id: executionId,
      result: "unknown",
    },
    {
      execution_id: executionId,
      result: null,
    },
    {
      execution_id: executionId,
    },
    {
      execution_id: executionId,
      status: "succeeded",
    },
  ])("rejects invalid reconciliation responses: %j", async (response) => {
    respond(response);

    await expect(
      reconcileRemediationRecovery(token, executionId),
    ).rejects.toMatchObject({
      code: "invalid_response",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe.each([
  {
    name: "recovery history",
    request: getRemediationRecoveryAttempts,
  },
  {
    name: "recovery reconciliation",
    request: reconcileRemediationRecovery,
  },
])("Remediation $name request protection", ({ request }) => {
  it("rejects invalid execution identifiers before requesting", async () => {
    await expect(request(token, "invalid-id")).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([401, 403, 404, 409, 422, 500, 503])(
    "preserves sanitized HTTP errors without retrying: %s",
    async (status) => {
      respond(
        {
          detail: "Sensitive internal recovery information",
        },
        status,
      );

      await expect(request(token, executionId)).rejects.toMatchObject({
        code: "http_error",
        status,
        message: "API request failed: http_error",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not repeat a request after an uncertain network outcome", async () => {
    fetchMock.mockRejectedValueOnce(
      new Error("Sensitive internal network information"),
    );

    await expect(request(token, executionId)).rejects.toMatchObject({
      code: "network_error",
      message: "API request failed: network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("preserves request cancellation without retrying", async () => {
    const controller = new AbortController();

    const cancellation = new DOMException(
      "Recovery request cancelled",
      "AbortError",
    );

    fetchMock.mockImplementationOnce(async () => {
      controller.abort();

      throw cancellation;
    });

    await expect(request(token, executionId, controller.signal)).rejects.toBe(
      cancellation,
    );

    expect(controller.signal.aborted).toBe(true);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(controller.signal);
  });
});
