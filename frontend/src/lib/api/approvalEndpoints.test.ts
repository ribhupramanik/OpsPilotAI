import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getRemediationReview, recordRemediationApproval } from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "a".repeat(64);

const attemptId = "7c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const investigationId = "4a57e644-73de-40d4-9946-d3be5d7af6f0";

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const approvalId = "8c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const fingerprint = "b".repeat(64);

const previousFingerprint = "c".repeat(64);

const timestamp = "2026-12-09T04:55:00Z";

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
    title: "Elevated HTTP error rate",
    first_observed_at: timestamp,
    last_observed_at: timestamp,
  },
  report: {
    status: "completed",
    summary: "Elevated HTTP error rates observed.",
    hypotheses: [
      {
        statement: "A dependency may be unavailable.",
        confidence: "medium",
        evidence_ids: ["E1", "E3", "E5"],
      },
    ],
    recommended_actions: ["Inspect operational health."],
    limitations: ["Dependency telemetry is unavailable."],
  },
  evidence: [
    {
      evidence_id: "E1",
      source: "prometheus",
      summary: "Service availability equals one.",
      observed_at: timestamp,
    },
    {
      evidence_id: "E3",
      source: "prometheus",
      summary: "HTTP error rate equals 100 percent.",
      observed_at: timestamp,
    },
    {
      evidence_id: "E5",
      source: "loki",
      summary: "HTTP 503 responses observed.",
      observed_at: timestamp,
    },
  ],
  tool_calls_used: 2,
  error_code: null,
  error_stage: null,
  created_at: timestamp,
};

const attempt = {
  id: attemptId,
  investigation_id: investigationId,
  model_name: "openai/gpt-oss-20b",
  status: "planned",
  plan: {
    summary: "Inspect and recover the sandbox service.",
    actions: [
      {
        action: "check_service_health",
        target_service: "demo-api",
        reason: "Check service availability.",
        evidence_ids: ["E1"],
      },
      {
        action: "inspect_service_metrics",
        target_service: "demo-api",
        reason: "Inspect the elevated error rate.",
        evidence_ids: ["E3"],
      },
      {
        action: "reset_demo_fault",
        target_service: "demo-api",
        reason: "Restore normal sandbox operation.",
        evidence_ids: ["E3", "E5"],
      },
    ],
    limitations: ["Dependency telemetry is unavailable."],
  },
  abstention: null,
  risk_level: "medium",
  changes_state: true,
  requires_approval: true,
  error_code: null,
  created_at: timestamp,
};

const approval = {
  id: approvalId,
  remediation_attempt_id: attemptId,
  reviewer_id: "local-operator",
  decision: "approved",
  reason: "Reviewed the proposed actions and evidence.",
  review_fingerprint: fingerprint,
  fingerprint_version: 1,
  decided_at: timestamp,
};

const review = {
  attempt,
  investigation,
  review_fingerprint: fingerprint,
  fingerprint_version: 1,
  approval: null,
  approval_matches_current_review: null,
};

const approvedReview = {
  ...review,
  approval,
  approval_matches_current_review: true,
};

const approvalRequest = {
  decision: "approved",
  reason: "Reviewed the proposed actions and evidence.",
  review_fingerprint: fingerprint,
} as const;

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

describe("Remediation review API", () => {
  it("retrieves an authenticated fingerprint-bound review without an existing decision", async () => {
    const controller = new AbortController();

    respond(review);

    await expect(
      getRemediationReview(token, attemptId, controller.signal),
    ).resolves.toEqual(review);

    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, options] = fetchMock.mock.calls[0];

    expect(url).toBe(`/api/remediation-attempts/${attemptId}/review`);

    expect(options?.method).toBe("GET");
    expect(options?.body).toBeUndefined();
    expect(options?.cache).toBe("no-store");
    expect(options?.signal).toBe(controller.signal);

    expect(new Headers(options?.headers).get("Authorization")).toBe(
      `Bearer ${token}`,
    );
  });

  it.each(["approved", "rejected"])(
    "accepts a persisted final decision matching the current review: %s",
    async (decision) => {
      const response = {
        ...approvedReview,
        approval: {
          ...approval,
          decision,
        },
      };

      respond(response);

      await expect(getRemediationReview(token, attemptId)).resolves.toEqual(
        response,
      );
    },
  );

  it("preserves historical decisions that no longer match the current review", async () => {
    const response = {
      ...approvedReview,
      approval: {
        ...approval,
        review_fingerprint: previousFingerprint,
      },
      approval_matches_current_review: false,
    };

    respond(response);

    await expect(getRemediationReview(token, attemptId)).resolves.toEqual(
      response,
    );
  });

  it("accepts equivalent UUID casing across review records", async () => {
    const response = {
      ...approvedReview,
      attempt: {
        ...attempt,
        id: attemptId.toUpperCase(),
        investigation_id: investigationId.toUpperCase(),
      },
      approval: {
        ...approval,
        remediation_attempt_id: attemptId.toUpperCase(),
      },
    };

    respond(response);

    await expect(getRemediationReview(token, attemptId)).resolves.toEqual(
      response,
    );
  });

  it("rejects invalid attempt identifiers before retrieval", async () => {
    await expect(
      getRemediationReview(token, "invalid-id"),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    { review_fingerprint: "invalid" },
    { review_fingerprint: "b".repeat(63) },
    { review_fingerprint: "B".repeat(64) },
    { review_fingerprint: "g".repeat(64) },
    { fingerprint_version: 2 },
    { fingerprint_version: "1" },
    { approval: undefined },
    { approval_matches_current_review: undefined },
    { approval_matches_current_review: true },
    { approval_matches_current_review: false },
  ])("rejects malformed review metadata: %j", async (overrides) => {
    respond({
      ...review,
      ...overrides,
    });

    await expect(getRemediationReview(token, attemptId)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([
    {
      ...attempt,
      id: incidentId,
    },
    {
      ...attempt,
      investigation_id: incidentId,
    },
    {
      ...attempt,
      risk_level: "low",
    },
    {
      ...attempt,
      requires_approval: false,
    },
    {
      ...attempt,
      plan: {
        ...attempt.plan,
        actions: attempt.plan.actions.slice(0, 2),
      },
      risk_level: "low",
      changes_state: false,
      requires_approval: false,
    },
    {
      ...attempt,
      status: "failed",
      plan: null,
      risk_level: null,
      changes_state: null,
      requires_approval: null,
      error_code: "planning_failed",
    },
    {
      ...attempt,
      plan: {
        ...attempt.plan,
        actions: attempt.plan.actions.map((action) => ({
          ...action,
          evidence_ids: ["E99"],
        })),
      },
    },
  ])(
    "rejects ineligible or inconsistent remediation proposals: %j",
    async (invalidAttempt) => {
      respond({
        ...review,
        attempt: invalidAttempt,
      });

      await expect(
        getRemediationReview(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    {
      ...investigation,
      id: incidentId,
    },
    {
      ...investigation,
      incident_context: {
        ...investigation.incident_context,
        service_name: "unsupported-service",
      },
    },
    {
      ...investigation,
      status: "insufficient_evidence",
      report: {
        status: "insufficient_evidence",
        summary: "Evidence unavailable.",
        hypotheses: [],
        recommended_actions: [],
        limitations: ["Operational telemetry unavailable."],
      },
      evidence: [],
    },
    {
      ...investigation,
      report: {
        ...investigation.report,
        hypotheses: [
          {
            statement: "Requests are failing.",
            confidence: "medium",
            evidence_ids: ["E1", "E3"],
          },
        ],
      },
      evidence: investigation.evidence.filter(
        (evidence) => evidence.evidence_id !== "E5",
      ),
    },
  ])(
    "rejects incompatible originating investigation records: %j",
    async (origin) => {
      respond({
        ...review,
        investigation: origin,
      });

      await expect(
        getRemediationReview(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([
    { id: "invalid-id" },
    { remediation_attempt_id: incidentId },
    { reviewer_id: "" },
    { reviewer_id: " " },
    { reviewer_id: "a".repeat(256) },
    { decision: "pending" },
    { reason: "" },
    { reason: " " },
    { reason: "a".repeat(501) },
    { review_fingerprint: "invalid" },
    { fingerprint_version: 2 },
    { decided_at: "invalid-timestamp" },
    { decided_at: "2026-12-09T04:55:00" },
  ])("rejects invalid persisted approval records: %j", async (overrides) => {
    respond({
      ...approvedReview,
      approval: {
        ...approval,
        ...overrides,
      },
    });

    await expect(getRemediationReview(token, attemptId)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it.each([
    {
      ...approvedReview,
      approval_matches_current_review: null,
    },
    {
      ...approvedReview,
      approval_matches_current_review: false,
    },
    {
      ...approvedReview,
      approval: {
        ...approval,
        review_fingerprint: previousFingerprint,
      },
    },
  ])(
    "rejects inconsistent approval fingerprint matching metadata: %j",
    async (response) => {
      respond(response);

      await expect(
        getRemediationReview(token, attemptId),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it.each([401, 403, 404, 409, 503])(
    "preserves sanitized review retrieval errors: %s",
    async (status) => {
      respond({ detail: "Sensitive internal review information" }, status);

      await expect(
        getRemediationReview(token, attemptId),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not automatically retry failed review retrieval", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Network failure"));

    await expect(getRemediationReview(token, attemptId)).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("Remediation approval API", () => {
  it.each(["approved", "rejected"] as const)(
    "records an explicit fingerprint-bound decision: %s",
    async (decision) => {
      const controller = new AbortController();

      const request = {
        ...approvalRequest,
        decision,
      };

      respond(
        {
          approval_id: approvalId,
        },
        201,
      );

      await expect(
        recordRemediationApproval(token, attemptId, request, controller.signal),
      ).resolves.toEqual({
        approval_id: approvalId,
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);

      const [url, options] = fetchMock.mock.calls[0];

      expect(url).toBe(`/api/remediation-attempts/${attemptId}/approval`);

      expect(options?.method).toBe("POST");
      expect(options?.cache).toBe("no-store");
      expect(options?.signal).toBe(controller.signal);

      expect(JSON.parse(options?.body as string)).toEqual(request);

      const headers = new Headers(options?.headers);

      expect(headers.get("Authorization")).toBe(`Bearer ${token}`);

      expect(headers.get("Content-Type")).toBe("application/json");
    },
  );

  it("normalizes surrounding whitespace in the decision reason", async () => {
    respond(
      {
        approval_id: approvalId,
      },
      201,
    );

    await recordRemediationApproval(token, attemptId, {
      ...approvalRequest,
      reason: `  ${approvalRequest.reason}  `,
    });

    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toEqual(
      approvalRequest,
    );
  });

  it("accepts the maximum permitted reason length", async () => {
    respond(
      {
        approval_id: approvalId,
      },
      201,
    );

    const request = {
      ...approvalRequest,
      reason: "a".repeat(500),
    };

    await expect(
      recordRemediationApproval(token, attemptId, request),
    ).resolves.toEqual({
      approval_id: approvalId,
    });

    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toEqual(
      request,
    );
  });

  it("rejects invalid remediation identifiers before submission", async () => {
    await expect(
      recordRemediationApproval(token, "invalid-id", approvalRequest),
    ).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    { decision: "pending" },
    { decision: undefined },
    { reason: "" },
    { reason: "   " },
    { reason: undefined },
    { reason: "a".repeat(501) },
    { reason: 123 },
    { review_fingerprint: undefined },
    { review_fingerprint: "b".repeat(63) },
    { review_fingerprint: "b".repeat(65) },
    { review_fingerprint: "B".repeat(64) },
    { review_fingerprint: "g".repeat(64) },
    { reviewer_id: "another-operator" },
    { fingerprint_version: 1 },
    { execute: true },
  ])(
    "rejects malformed or unauthorized approval fields: %j",
    async (overrides) => {
      const request = {
        ...approvalRequest,
        ...overrides,
      };

      await expect(
        recordRemediationApproval(
          token,
          attemptId,
          request as Parameters<typeof recordRemediationApproval>[2],
        ),
      ).rejects.toMatchObject({
        code: "invalid_request",
      });

      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it.each([{}, { approval_id: "invalid-id" }, { approval_id: null }])(
    "rejects malformed decision creation responses: %j",
    async (response) => {
      respond(response, 201);

      await expect(
        recordRemediationApproval(token, attemptId, approvalRequest),
      ).rejects.toMatchObject({
        code: "invalid_response",
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each([401, 403, 404, 409, 422, 503])(
    "preserves sanitized approval submission errors without retrying: %s",
    async (status) => {
      respond({ detail: "Sensitive internal approval information" }, status);

      await expect(
        recordRemediationApproval(token, attemptId, approvalRequest),
      ).rejects.toMatchObject({
        code: "http_error",
        status,
      });

      expect(fetchMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not repeat an approval request with an uncertain network outcome", async () => {
    fetchMock.mockRejectedValueOnce(new Error("Connection interrupted"));

    await expect(
      recordRemediationApproval(token, attemptId, approvalRequest),
    ).rejects.toMatchObject({
      code: "network_error",
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
