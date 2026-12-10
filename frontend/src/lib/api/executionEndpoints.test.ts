import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createRemediationExecution,
  getRemediationExecution,
  getRemediationExecutionForAttempt,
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

  const pendingRecoveryExecution = {
    ...approvalRequiredExecution,
    status: "pending_recovery",
    started_at: startedAt,
    acknowledgement_received_at: "2026-12-10T05:30:02Z",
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
});
