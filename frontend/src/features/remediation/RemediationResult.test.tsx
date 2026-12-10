import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import {
  createRemediationAttempt,
  getInvestigation,
  getRemediationAttempt,
  listIncidents,
  getRemediationReview,
  recordRemediationApproval,
  getRemediationExecutionForAttempt,
  createRemediationExecution,
  getRemediationExecution,
  getRemediationRecoveryAttempts,
  reconcileRemediationRecovery,
} from "../../lib/api/endpoints";
import type {
  Investigation,
  RemediationAttempt,
  Approval,
  RemediationReview,
  RemediationExecution,
} from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  createRemediationAttempt: vi.fn(),
  getInvestigation: vi.fn(),
  getRemediationAttempt: vi.fn(),
  listIncidents: vi.fn(),
  getDashboardSummary: vi.fn(),
  getReadiness: vi.fn(),
  getRemediationReview: vi.fn(),
  recordRemediationApproval: vi.fn(),
  getRemediationExecutionForAttempt: vi.fn(),
  createRemediationExecution: vi.fn(),
  getRemediationExecution: vi.fn(),
  getRemediationRecoveryAttempts: vi.fn(),
  reconcileRemediationRecovery: vi.fn(),
}));

const getRemediationExecutionMock = vi.mocked(getRemediationExecution);

const getRemediationExecutionForAttemptMock = vi.mocked(
  getRemediationExecutionForAttempt,
);

const getRemediationRecoveryAttemptsMock = vi.mocked(
  getRemediationRecoveryAttempts,
);

const reconcileRemediationRecoveryMock = vi.mocked(
  reconcileRemediationRecovery,
);

const createRemediationExecutionMock = vi.mocked(createRemediationExecution);

const getRemediationReviewMock = vi.mocked(getRemediationReview);

const recordRemediationApprovalMock = vi.mocked(recordRemediationApproval);

const createRemediationAttemptMock = vi.mocked(createRemediationAttempt);

const getInvestigationMock = vi.mocked(getInvestigation);

const getRemediationAttemptMock = vi.mocked(getRemediationAttempt);

const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const investigationId = "4a57e644-73de-40d4-9946-d3be5d7af6f0";

const attemptId = "7c83da31-5f1c-4c12-a2c8-712ae2983bcd";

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
    first_observed_at: "2026-12-09T04:51:00Z",
    last_observed_at: "2026-12-09T04:52:05Z",
  },
  report: {
    status: "completed",
    summary: "Elevated HTTP error rates were observed.",
    hypotheses: [
      {
        statement: "An upstream dependency may be unavailable.",
        confidence: "medium",
        evidence_ids: ["E1", "E3", "E5"],
      },
    ],
    recommended_actions: ["Inspect operational service health."],
    limitations: ["Dependency telemetry is unavailable."],
  },
  evidence: [
    {
      evidence_id: "E1",
      source: "prometheus",
      observed_at: "2026-12-09T04:52:05Z",
      summary: "Service availability equals one.",
    },
    {
      evidence_id: "E3",
      source: "prometheus",
      observed_at: "2026-12-09T04:52:05Z",
      summary: "HTTP error rate equals 100 percent.",
    },
    {
      evidence_id: "E5",
      source: "loki",
      observed_at: "2026-12-09T04:52:05Z",
      summary: "HTTP 503 responses were observed.",
    },
  ],
  tool_calls_used: 2,
  error_code: null,
  error_stage: null,
  created_at: "2026-12-09T04:53:00Z",
} satisfies Investigation;

const planned = {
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
        reason: "Verify current service health.",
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
    limitations: ["Upstream dependency telemetry is unavailable."],
  },
  abstention: null,
  risk_level: "medium",
  changes_state: true,
  requires_approval: true,
  error_code: null,
  created_at: "2026-12-09T04:55:00Z",
} satisfies RemediationAttempt;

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
} satisfies RemediationAttempt;

const failed = {
  ...abstained,
  status: "failed",
  abstention: null,
  error_code: "planning_failed",
} satisfies RemediationAttempt;

const reviewFingerprint = "b".repeat(64);

const previousReviewFingerprint = "c".repeat(64);

const approvalId = "8c83da31-5f1c-4c12-a2c8-712ae2983bcd";

const approval = {
  id: approvalId,
  remediation_attempt_id: attemptId,
  reviewer_id: "local-operator",
  decision: "approved",
  reason: "Reviewed the proposed actions and supporting evidence.",
  review_fingerprint: reviewFingerprint,
  fingerprint_version: 1,
  decided_at: "2026-12-09T04:56:00Z",
} satisfies Approval;

const review = {
  attempt: planned,
  investigation,
  review_fingerprint: reviewFingerprint,
  fingerprint_version: 1,
  approval: null,
  approval_matches_current_review: null,
} satisfies RemediationReview;

function renderResult(path = `/remediation/${attemptId}`) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

async function connectOperator() {
  const user = userEvent.setup();

  await user.type(screen.getByLabelText("Operator token"), validToken);

  await user.click(
    screen.getByRole("button", {
      name: "Connect",
    }),
  );

  await screen.findByText("Connected");

  return user;
}

beforeEach(() => {
  createRemediationAttemptMock.mockReset();
  getInvestigationMock.mockReset();
  getRemediationAttemptMock.mockReset();
  listIncidentsMock.mockReset();
  getRemediationReviewMock.mockReset();
  recordRemediationApprovalMock.mockReset();

  getRemediationRecoveryAttemptsMock.mockReset();

  reconcileRemediationRecoveryMock.mockReset();

  getRemediationRecoveryAttemptsMock.mockResolvedValue([]);

  getRemediationExecutionMock.mockReset();

  getRemediationExecutionForAttemptMock.mockReset();

  createRemediationExecutionMock.mockReset();

  getRemediationExecutionForAttemptMock.mockRejectedValue(
    new ApiError("http_error", 404),
  );

  createRemediationAttemptMock.mockResolvedValue({
    attempt_id: attemptId,
  });

  getInvestigationMock.mockResolvedValue(investigation);

  getRemediationAttemptMock.mockResolvedValue(planned);

  listIncidentsMock.mockResolvedValue({
    items: [],
    limit: 1,
    offset: 0,
  });

  getRemediationReviewMock.mockResolvedValue(review);

  recordRemediationApprovalMock.mockResolvedValue({
    approval_id: approvalId,
  });
});

afterEach(cleanup);

describe("Remediation result workspace", () => {
  it("protects persisted remediation results while disconnected", () => {
    renderResult();

    expect(
      screen.getByRole("heading", {
        name: "Remediation attempt",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(getRemediationAttemptMock).not.toHaveBeenCalled();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("retrieves and presents a persisted approval-required remediation plan", async () => {
    renderResult();

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: "Remediation attempt",
      }),
    ).toBeInTheDocument();

    expect(await screen.findByText(planned.plan.summary)).toBeInTheDocument();

    expect(screen.getByText("Planned")).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Risk classification",
        }),
      ).getByText("Medium"),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "State change",
        }),
      ).getByText("Yes"),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Approval requirement",
        }),
      ).getByText("Required"),
    ).toBeInTheDocument();

    expect(screen.getByText(planned.model_name)).toBeInTheDocument();

    expect(screen.getByText("2026-12-09 04:55:00 UTC")).toBeInTheDocument();

    expect(getRemediationAttemptMock).toHaveBeenCalledWith(
      validToken,
      attemptId,
      expect.any(AbortSignal),
    );

    expect(createRemediationAttemptMock).not.toHaveBeenCalled();

    expect(
      screen.getByText(
        "This proposal does not authorize or execute remediation.",
      ),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("button", {
        name: /approve|reject|execute/i,
      }),
    ).not.toBeInTheDocument();
  });

  it("preserves action ordering, targets and supporting evidence identifiers", async () => {
    renderResult();

    await connectOperator();

    const actionRegion = await screen.findByRole("region", {
      name: "Proposed actions",
    });

    const actions = within(actionRegion).getAllByRole("article");

    expect(actions).toHaveLength(3);

    const labels = [
      "Check service health",
      "Inspect service metrics",
      "Reset demo fault",
    ];

    for (const [index, action] of planned.plan.actions.entries()) {
      const article = within(actions[index]);

      expect(article.getByText(labels[index])).toBeInTheDocument();

      expect(article.getByText(action.target_service)).toBeInTheDocument();

      expect(article.getByText(action.reason)).toBeInTheDocument();

      for (const identifier of action.evidence_ids) {
        expect(article.getByText(identifier)).toBeInTheDocument();
      }
    }

    expect(within(actions[0]).getByText("Read-only")).toBeInTheDocument();

    expect(within(actions[1]).getByText("Read-only")).toBeInTheDocument();

    expect(within(actions[2]).getByText("State-changing")).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Remediation limitations",
        }),
      ).getByText(planned.plan.limitations[0]),
    ).toBeInTheDocument();
  });

  it("presents diagnostic-only plans without claiming approval is required", async () => {
    getRemediationAttemptMock.mockResolvedValue({
      ...planned,
      plan: {
        ...planned.plan,
        actions: planned.plan.actions.slice(0, 2),
        limitations: [],
      },
      risk_level: "low",
      changes_state: false,
      requires_approval: false,
    });

    renderResult();

    await connectOperator();

    await screen.findByText(planned.plan.summary);

    expect(
      within(
        screen.getByRole("region", {
          name: "Risk classification",
        }),
      ).getByText("Low"),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "State change",
        }),
      ).getByText("No"),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Approval requirement",
        }),
      ).getByText("Not required"),
    ).toBeInTheDocument();

    expect(screen.getByText("No limitations reported.")).toBeInTheDocument();

    expect(screen.queryByText("Reset demo fault")).not.toBeInTheDocument();
  });

  it("presents abstention without inventing a remediation plan", async () => {
    getRemediationAttemptMock.mockResolvedValue(abstained);

    renderResult();

    await connectOperator();

    expect(await screen.findByText("Abstained")).toBeInTheDocument();

    expect(screen.getByText(abstained.abstention.summary)).toBeInTheDocument();

    expect(
      screen.getByText(abstained.abstention.limitations[0]),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Proposed actions",
      }),
    ).not.toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Risk classification",
        }),
      ).getByText("Unavailable"),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Approval requirement",
        }),
      ).getByText("Unavailable"),
    ).toBeInTheDocument();
  });

  it("presents failed planning without exposing internal errors", async () => {
    getRemediationAttemptMock.mockResolvedValue({
      ...failed,
      error_code: "sensitive_internal_error",
    });

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Remediation planning failed."),
    ).toBeInTheDocument();

    expect(screen.getByText("Failed")).toBeInTheDocument();

    expect(
      screen.queryByText("sensitive_internal_error"),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Proposed actions",
      }),
    ).not.toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("rejects invalid remediation identifiers before retrieval", async () => {
    renderResult("/remediation/invalid-identifier");

    await connectOperator();

    expect(
      await screen.findByText("Invalid remediation attempt identifier."),
    ).toBeInTheDocument();

    expect(getRemediationAttemptMock).not.toHaveBeenCalled();
  });

  it("displays a loading state during persisted result retrieval", async () => {
    let resolveAttempt!: (value: RemediationAttempt) => void;

    const pendingAttempt = new Promise<RemediationAttempt>((resolve) => {
      resolveAttempt = resolve;
    });

    getRemediationAttemptMock.mockReturnValue(pendingAttempt);

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Loading remediation results..."),
    ).toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();

    await act(async () => {
      resolveAttempt(planned);
    });

    expect(await screen.findByText(planned.plan.summary)).toBeInTheDocument();
  });

  it("displays a not-found state for missing remediation attempts", async () => {
    getRemediationAttemptMock.mockRejectedValue(
      new ApiError("http_error", 404),
    );

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Remediation attempt not found."),
    ).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal failure"),
  ])(
    "sanitizes retrieval failures and allows read-only retries: %s",
    async (error) => {
      getRemediationAttemptMock.mockRejectedValueOnce(error);

      renderResult();

      const user = await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to load remediation results.",
      );

      expect(
        screen.queryByText("Sensitive internal failure"),
      ).not.toBeInTheDocument();

      await user.click(
        screen.getByRole("button", {
          name: "Retry",
        }),
      );

      expect(await screen.findByText(planned.plan.summary)).toBeInTheDocument();

      expect(getRemediationAttemptMock).toHaveBeenCalledTimes(2);

      expect(createRemediationAttemptMock).not.toHaveBeenCalled();
    },
  );

  it("invalidates the operator session after an unauthorized result request", async () => {
    getRemediationAttemptMock.mockRejectedValue(
      new ApiError("http_error", 401),
    );

    renderResult();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getRemediationAttemptMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("removes persisted remediation results after disconnection", async () => {
    renderResult();

    const user = await connectOperator();

    await screen.findByText(planned.plan.summary);

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("cancels pending result retrieval on disconnection", async () => {
    let resolveAttempt!: (value: RemediationAttempt) => void;

    const pendingAttempt = new Promise<RemediationAttempt>((resolve) => {
      resolveAttempt = resolve;
    });

    getRemediationAttemptMock.mockReturnValue(pendingAttempt);

    renderResult();

    const user = await connectOperator();

    await waitFor(() => {
      expect(getRemediationAttemptMock).toHaveBeenCalledTimes(1);
    });

    const signal = getRemediationAttemptMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveAttempt(planned);
      await pendingAttempt;
    });

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("opens a recorded remediation attempt and returns to the originating investigation", async () => {
    renderResult(`/investigations/${investigationId}`);

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Generate remediation plan",
      }),
    );

    await user.click(
      await screen.findByRole("link", {
        name: "View remediation attempt",
      }),
    );

    expect(await screen.findByText(planned.plan.summary)).toBeInTheDocument();

    const backLink = screen.getByRole("link", {
      name: "Back to investigation",
    });

    expect(backLink).toHaveAttribute(
      "href",
      `/investigations/${investigationId}`,
    );

    await user.click(backLink);

    expect(
      await screen.findByText(investigation.report.summary),
    ).toBeInTheDocument();

    expect(
      await screen.findByText("Remediation attempt recorded."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Generate remediation plan",
      }),
    ).toBeDisabled();

    expect(createRemediationAttemptMock).toHaveBeenCalledTimes(1);
  });

  it("presents log inspection as a read-only action with an originating evidence reference", async () => {
    getRemediationAttemptMock.mockResolvedValue({
      ...planned,
      plan: {
        ...planned.plan,
        actions: [
          {
            action: "inspect_service_logs",
            target_service: "demo-api",
            reason: "Inspect recent application errors.",
            evidence_ids: ["E5"],
          },
        ],
        limitations: [],
      },
      risk_level: "low",
      changes_state: false,
      requires_approval: false,
    });

    renderResult();

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Proposed actions",
    });

    const article = within(region).getByRole("article");

    expect(
      within(article).getByText("Inspect service logs"),
    ).toBeInTheDocument();

    expect(within(article).getByText("Read-only")).toBeInTheDocument();

    expect(
      within(article).getByText("Inspect recent application errors."),
    ).toBeInTheDocument();

    expect(
      within(article).getByRole("link", {
        name: "E5",
      }),
    ).toHaveAttribute("href", `/investigations/${investigationId}#evidence-E5`);

    expect(createRemediationAttemptMock).not.toHaveBeenCalled();
  });
});

describe("Remediation evidence verification", () => {
  const verificationRegion = "Evidence reference verification";

  it("verifies remediation evidence against the originating investigation", async () => {
    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Evidence references verified."),
    ).toBeInTheDocument();

    const region = screen.getByRole("region", {
      name: verificationRegion,
    });

    expect(region).toHaveTextContent(
      "3 unique evidence references verified across 3 proposed actions.",
    );

    expect(getInvestigationMock).toHaveBeenCalledWith(
      validToken,
      investigationId,
      expect.any(AbortSignal),
    );

    expect(
      within(region).getByText(
        "Evidence verification does not establish authorization or current execution eligibility.",
      ),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("button", {
        name: /approve|reject|execute/i,
      }),
    ).not.toBeInTheDocument();

    expect(createRemediationAttemptMock).not.toHaveBeenCalled();
  });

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
        summary: "Insufficient operational evidence.",
        hypotheses: [],
        recommended_actions: [],
        limitations: ["Relevant telemetry was unavailable."],
      },
      evidence: [],
    },
  ] satisfies Investigation[])(
    "rejects incompatible originating investigation records: %j",
    async (origin) => {
      getInvestigationMock.mockResolvedValue(origin);

      renderResult();

      await connectOperator();

      expect(
        await screen.findByText("Evidence verification failed."),
      ).toBeInTheDocument();

      expect(
        screen.getByRole("region", {
          name: verificationRegion,
        }),
      ).toHaveTextContent(
        "The remediation proposal could not be validated against its originating investigation.",
      );

      expect(
        screen.queryByText("Evidence references verified."),
      ).not.toBeInTheDocument();

      expect(screen.getByText(planned.plan.summary)).toBeInTheDocument();

      expect(createRemediationAttemptMock).not.toHaveBeenCalled();
    },
  );

  it("rejects proposed actions referencing evidence absent from the originating investigation", async () => {
    getRemediationAttemptMock.mockResolvedValue({
      ...planned,
      plan: {
        ...planned.plan,
        actions: planned.plan.actions.map((action) =>
          action.action === "reset_demo_fault"
            ? {
                ...action,
                evidence_ids: ["E3", "E99"],
              }
            : action,
        ),
      },
    });

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Evidence verification failed."),
    ).toBeInTheDocument();

    const region = screen.getByRole("region", {
      name: verificationRegion,
    });

    expect(region).toHaveTextContent("Missing evidence references:");

    expect(within(region).getByText("E99")).toBeInTheDocument();

    expect(
      screen.queryByText("Evidence references verified."),
    ).not.toBeInTheDocument();

    expect(screen.getByText(planned.plan.summary)).toBeInTheDocument();
  });

  it("does not claim evidence is verified while the originating investigation is loading", async () => {
    let resolveInvestigation!: (value: Investigation) => void;

    const pendingInvestigation = new Promise<Investigation>((resolve) => {
      resolveInvestigation = resolve;
    });

    getInvestigationMock.mockReturnValue(pendingInvestigation);

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Verifying remediation evidence..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText("Evidence references verified."),
    ).not.toBeInTheDocument();

    expect(screen.getByText(planned.plan.summary)).toBeInTheDocument();

    await act(async () => {
      resolveInvestigation(investigation);
      await pendingInvestigation;
    });

    expect(
      await screen.findByText("Evidence references verified."),
    ).toBeInTheDocument();
  });

  it("sanitizes investigation retrieval failures and allows evidence verification to be retried", async () => {
    getInvestigationMock.mockRejectedValueOnce(
      new Error("Sensitive investigation retrieval failure"),
    );

    renderResult();

    const user = await connectOperator();

    expect(
      await screen.findByText("Unable to verify remediation evidence."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText("Sensitive investigation retrieval failure"),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByText("Evidence references verified."),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Retry evidence verification",
      }),
    );

    expect(
      await screen.findByText("Evidence references verified."),
    ).toBeInTheDocument();

    expect(getInvestigationMock).toHaveBeenCalledTimes(2);

    expect(getRemediationAttemptMock).toHaveBeenCalledTimes(1);

    expect(createRemediationAttemptMock).not.toHaveBeenCalled();
  });

  it.each([abstained, failed])(
    "does not retrieve supporting evidence for non-planned outcomes: $status",
    async (attempt) => {
      getRemediationAttemptMock.mockResolvedValue(attempt);

      renderResult();

      await connectOperator();

      await screen.findByRole("region", {
        name: "Remediation metadata",
      });

      expect(getInvestigationMock).not.toHaveBeenCalled();

      expect(
        screen.queryByRole("region", {
          name: verificationRegion,
        }),
      ).not.toBeInTheDocument();
    },
  );

  it("invalidates the operator session after unauthorized evidence retrieval", async () => {
    getInvestigationMock.mockRejectedValue(new ApiError("http_error", 401));

    renderResult();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getInvestigationMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: verificationRegion,
      }),
    ).not.toBeInTheDocument();
  });

  it("cancels pending evidence retrieval and removes protected data on disconnection", async () => {
    let resolveInvestigation!: (value: Investigation) => void;

    const pendingInvestigation = new Promise<Investigation>((resolve) => {
      resolveInvestigation = resolve;
    });

    getInvestigationMock.mockReturnValue(pendingInvestigation);

    renderResult();

    const user = await connectOperator();

    await screen.findByText("Verifying remediation evidence...");

    const signal = getInvestigationMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveInvestigation(investigation);
      await pendingInvestigation;
    });

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByText("Evidence references verified."),
    ).not.toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("accepts equivalent investigation UUID casing during evidence verification", async () => {
    getInvestigationMock.mockResolvedValue({
      ...investigation,
      id: investigationId.toUpperCase(),
    });

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Evidence references verified."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("region", {
        name: "Evidence reference verification",
      }),
    ).toHaveTextContent(
      "3 unique evidence references verified across 3 proposed actions.",
    );
  });

  it("reports repeated missing evidence references only once", async () => {
    getRemediationAttemptMock.mockResolvedValue({
      ...planned,
      plan: {
        ...planned.plan,
        actions: planned.plan.actions.map((action) => ({
          ...action,
          evidence_ids: [...action.evidence_ids, "E99"],
        })),
      },
    });

    renderResult();

    await connectOperator();

    await screen.findByText("Evidence verification failed.");

    const region = screen.getByRole("region", {
      name: "Evidence reference verification",
    });

    expect(within(region).getAllByText("E99")).toHaveLength(1);

    expect(
      screen.queryByText("Evidence references verified."),
    ).not.toBeInTheDocument();

    expect(createRemediationAttemptMock).not.toHaveBeenCalled();
  });
});

describe("Fingerprint-bound remediation review", () => {
  const reviewPath = `/remediation/${attemptId}/review`;

  it("protects the review workspace while disconnected", () => {
    renderResult(reviewPath);

    expect(
      screen.getByRole("heading", {
        name: "Remediation review",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(getRemediationReviewMock).not.toHaveBeenCalled();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();
  });

  it("retrieves and displays the fingerprint-bound review using a single review response", async () => {
    renderResult(reviewPath);

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: "Remediation review",
      }),
    ).toBeInTheDocument();

    const proposal = await screen.findByRole("region", {
      name: "Reviewed remediation proposal",
    });

    expect(proposal).toHaveTextContent(planned.plan.summary);

    const actions = within(proposal).getAllByRole("article");

    expect(actions).toHaveLength(3);

    for (const [index, action] of planned.plan.actions.entries()) {
      expect(actions[index]).toHaveTextContent(action.reason);

      expect(actions[index]).toHaveTextContent(action.target_service);

      for (const identifier of action.evidence_ids) {
        expect(
          within(actions[index]).getByText(identifier),
        ).toBeInTheDocument();
      }
    }

    expect(
      within(proposal).getByText(planned.plan.limitations[0]),
    ).toBeInTheDocument();

    const origin = screen.getByRole("region", {
      name: "Reviewed investigation",
    });

    expect(origin).toHaveTextContent(investigation.incident_context.title);

    expect(origin).toHaveTextContent(investigation.report.summary);

    expect(origin).toHaveTextContent(
      investigation.report.hypotheses[0].statement,
    );

    expect(origin).toHaveTextContent(investigation.report.limitations[0]);

    const evidence = screen.getByRole("region", {
      name: "Reviewed evidence",
    });

    for (const record of investigation.evidence) {
      expect(
        within(evidence).getByText(record.evidence_id),
      ).toBeInTheDocument();

      expect(evidence).toHaveTextContent(record.summary);
    }

    const integrity = screen.getByRole("region", {
      name: "Review integrity",
    });

    expect(within(integrity).getByText(reviewFingerprint)).toBeInTheDocument();

    expect(integrity).toHaveTextContent("Fingerprint version 1");

    expect(
      screen.getByRole("region", {
        name: "Authorization decision",
      }),
    ).toHaveTextContent("No final decision recorded.");

    expect(getRemediationReviewMock).toHaveBeenCalledWith(
      validToken,
      attemptId,
      expect.any(AbortSignal),
    );

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);

    expect(getRemediationAttemptMock).not.toHaveBeenCalled();

    expect(getInvestigationMock).not.toHaveBeenCalled();

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();

    expect(
      screen.queryByRole("button", {
        name: /approve|reject|execute/i,
      }),
    ).not.toBeInTheDocument();
  });

  it("presents authorization controls without selecting or submitting a default decision", async () => {
    renderResult(reviewPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    const approve = within(region).getByRole("radio", {
      name: "Approve",
    });

    const reject = within(region).getByRole("radio", {
      name: "Reject",
    });

    const reason = within(region).getByRole("textbox", {
      name: "Decision reason",
    });

    const submit = within(region).getByRole("button", {
      name: "Record decision",
    });

    expect(approve).not.toBeChecked();
    expect(reject).not.toBeChecked();
    expect(reason).toHaveValue("");
    expect(submit).toBeDisabled();

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it.each(["Approve", "Reject"])(
    "requires an explicit decision and a valid reason before enabling submission: %s",
    async (decision) => {
      renderResult(reviewPath);

      const user = await connectOperator();

      const region = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      const reason = within(region).getByRole("textbox", {
        name: "Decision reason",
      });

      const submit = within(region).getByRole("button", {
        name: "Record decision",
      });

      await user.type(reason, "Reviewed the supporting evidence.");

      expect(submit).toBeDisabled();

      await user.click(
        within(region).getByRole("radio", {
          name: decision,
        }),
      );

      expect(submit).toBeEnabled();

      await user.clear(reason);
      await user.type(reason, "   ");

      expect(submit).toBeDisabled();

      await user.clear(reason);
      await user.paste("x".repeat(501));

      expect(submit).toBeDisabled();

      await user.clear(reason);
      await user.paste("x".repeat(500));

      expect(submit).toBeEnabled();

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["approved", true],
    ["rejected", true],
    ["approved", false],
    ["rejected", false],
  ] as const)(
    "does not expose authorization controls for an existing decision: %s, current=%s",
    async (decision, matchesCurrentReview) => {
      getRemediationReviewMock.mockResolvedValue({
        ...review,
        approval: {
          ...approval,
          decision,
          review_fingerprint: matchesCurrentReview
            ? reviewFingerprint
            : previousReviewFingerprint,
        },
        approval_matches_current_review: matchesCurrentReview,
      });

      renderResult(reviewPath);

      await connectOperator();

      await screen.findByRole("region", {
        name: "Authorization decision",
      });

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
    },
  );

  it("opens the review from an approval-required remediation proposal and returns to the original result", async () => {
    renderResult();

    const user = await connectOperator();

    const reviewLink = await screen.findByRole("link", {
      name: "Review remediation proposal",
    });

    expect(reviewLink).toHaveAttribute("href", reviewPath);

    expect(getRemediationReviewMock).not.toHaveBeenCalled();

    await user.click(reviewLink);

    expect(await screen.findByText(reviewFingerprint)).toBeInTheDocument();

    const backLink = screen.getByRole("link", {
      name: "Back to remediation attempt",
    });

    expect(backLink).toHaveAttribute("href", `/remediation/${attemptId}`);

    await user.click(backLink);

    expect(
      await screen.findByRole("heading", {
        name: "Remediation attempt",
      }),
    ).toBeInTheDocument();

    expect(await screen.findByText(planned.plan.summary)).toBeInTheDocument();

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      ...planned,
      plan: {
        ...planned.plan,
        actions: planned.plan.actions.slice(0, 2),
      },
      risk_level: "low",
      changes_state: false,
      requires_approval: false,
    },
    abstained,
    failed,
  ] satisfies RemediationAttempt[])(
    "does not expose a review link for ineligible planning outcomes: %j",
    async (attempt) => {
      getRemediationAttemptMock.mockResolvedValue(attempt);

      renderResult();

      await connectOperator();

      await screen.findByRole("region", {
        name: "Remediation metadata",
      });

      expect(
        screen.queryByRole("link", {
          name: "Review remediation proposal",
        }),
      ).not.toBeInTheDocument();

      expect(getRemediationReviewMock).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["approved", "Approved"],
    ["rejected", "Rejected"],
  ] as const)(
    "displays a persisted decision matching the current review: %s",
    async (decision, label) => {
      getRemediationReviewMock.mockResolvedValue({
        ...review,
        approval: {
          ...approval,
          decision,
        },
        approval_matches_current_review: true,
      });

      renderResult(reviewPath);

      await connectOperator();

      const region = await screen.findByRole("region", {
        name: "Authorization decision",
      });

      expect(within(region).getByText(label)).toBeInTheDocument();

      expect(region).toHaveTextContent(approval.reviewer_id);

      expect(region).toHaveTextContent(approval.reason);

      expect(region).toHaveTextContent("2026-12-09 04:56:00 UTC");

      expect(region).toHaveTextContent("Decision matches the current review.");

      expect(region).toHaveTextContent(
        "A recorded approval does not execute remediation.",
      );

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();

      expect(
        screen.queryByRole("button", {
          name: /approve|reject|execute/i,
        }),
      ).not.toBeInTheDocument();
    },
  );

  it("preserves historical decisions without presenting them as current authorization", async () => {
    getRemediationReviewMock.mockResolvedValue({
      ...review,
      approval: {
        ...approval,
        review_fingerprint: previousReviewFingerprint,
      },
      approval_matches_current_review: false,
    });

    renderResult(reviewPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Authorization decision",
    });

    expect(region).toHaveTextContent("Historical decision");

    expect(region).toHaveTextContent("Approved");

    expect(region).toHaveTextContent(approval.reason);

    expect(region).toHaveTextContent(previousReviewFingerprint);

    expect(region).toHaveTextContent(
      "The recorded decision does not match the current review.",
    );

    expect(region).toHaveTextContent(
      "This decision must not authorize the current proposal.",
    );

    expect(
      within(region).queryByText("Decision matches the current review."),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it("rejects invalid remediation identifiers before review retrieval", async () => {
    renderResult("/remediation/invalid-id/review");

    await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid remediation attempt identifier.",
    );

    expect(getRemediationReviewMock).not.toHaveBeenCalled();
  });

  it("does not display review data while retrieval is pending", async () => {
    let resolveReview!: (value: RemediationReview) => void;

    const pendingReview = new Promise<RemediationReview>((resolve) => {
      resolveReview = resolve;
    });

    getRemediationReviewMock.mockReturnValue(pendingReview);

    renderResult(reviewPath);

    await connectOperator();

    expect(
      await screen.findByText("Loading remediation review..."),
    ).toBeInTheDocument();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();

    await act(async () => {
      resolveReview(review);
      await pendingReview;
    });

    expect(await screen.findByText(reviewFingerprint)).toBeInTheDocument();
  });

  it.each([
    [404, "Remediation attempt not found."],
    [409, "Remediation attempt is not eligible for review."],
  ] as const)(
    "displays a safe review rejection for HTTP %s",
    async (status, message) => {
      getRemediationReviewMock.mockRejectedValue(
        new ApiError("http_error", status),
      );

      renderResult(reviewPath);

      await connectOperator();

      expect(await screen.findByText(message)).toBeInTheDocument();

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      expect(screen.getByText("Connected")).toBeInTheDocument();

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
    },
  );

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal review failure"),
  ])(
    "sanitizes retrieval failures and permits read-only retries: %s",
    async (error) => {
      getRemediationReviewMock.mockRejectedValueOnce(error);

      renderResult(reviewPath);

      const user = await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to load remediation review.",
      );

      expect(
        screen.queryByText("Sensitive internal review failure"),
      ).not.toBeInTheDocument();

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      await user.click(
        screen.getByRole("button", {
          name: "Retry",
        }),
      );

      expect(await screen.findByText(reviewFingerprint)).toBeInTheDocument();

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
    },
  );

  it("invalidates the operator session after unauthorized review retrieval", async () => {
    getRemediationReviewMock.mockRejectedValue(new ApiError("http_error", 401));

    renderResult(reviewPath);

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();
  });

  it("cancels pending review retrieval and removes protected data on disconnection", async () => {
    let resolveReview!: (value: RemediationReview) => void;

    const pendingReview = new Promise<RemediationReview>((resolve) => {
      resolveReview = resolve;
    });

    getRemediationReviewMock.mockReturnValue(pendingReview);

    renderResult(reviewPath);

    const user = await connectOperator();

    await waitFor(() => {
      expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);
    });

    const signal = getRemediationReviewMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveReview(review);
      await pendingReview;
    });

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

    expect(screen.queryByText(planned.plan.summary)).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      ...review,
      attempt: failed,
    },
    {
      ...review,
      investigation: {
        ...investigation,
        status: "insufficient_evidence",
        report: {
          status: "insufficient_evidence",
          summary: "Supporting evidence unavailable.",
          hypotheses: [],
          recommended_actions: [],
          limitations: ["Required telemetry was unavailable."],
        },
        evidence: [],
      },
    },
  ] satisfies RemediationReview[])(
    "fails closed when an incompatible review reaches the presentation layer: %j",
    async (invalidReview) => {
      getRemediationReviewMock.mockResolvedValue(invalidReview);

      renderResult(reviewPath);

      await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Invalid remediation review response.",
      );

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
    },
  );

  it("presents the historical fault binding contained in the reviewed investigation", async () => {
    const faultState = {
      instance_id: "9c83da31-5f1c-4c12-a2c8-712ae2983bcd",
      generation: 3,
      mode: "dependency_failure",
      changed_at: "2026-12-09T04:51:00Z",
    } as const;

    getRemediationReviewMock.mockResolvedValue({
      ...review,
      investigation: {
        ...investigation,
        incident_context: {
          ...investigation.incident_context,
          fault_state: faultState,
        },
      },
    });

    renderResult(reviewPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Reviewed investigation",
    });

    expect(region).toHaveTextContent("Recorded fault-state binding");

    expect(region).toHaveTextContent(faultState.instance_id);

    expect(within(region).getByText("3")).toBeInTheDocument();

    expect(region).toHaveTextContent("dependency_failure");

    expect(region).toHaveTextContent(
      "This is historical investigation context, not a live fault-state check.",
    );

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it("preserves a historical rejection without authorizing the current review", async () => {
    getRemediationReviewMock.mockResolvedValue({
      ...review,
      approval: {
        ...approval,
        decision: "rejected",
        review_fingerprint: previousReviewFingerprint,
      },
      approval_matches_current_review: false,
    });

    renderResult(reviewPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Authorization decision",
    });

    expect(region).toHaveTextContent("Historical decision");

    expect(within(region).getByText("Rejected")).toBeInTheDocument();

    expect(region).toHaveTextContent(
      "This decision must not authorize the current proposal.",
    );
  });

  it("refreshes the complete review snapshot without retaining the previous fingerprint during retrieval", async () => {
    renderResult(reviewPath);

    const user = await connectOperator();

    await screen.findByText(reviewFingerprint);

    let resolveReview!: (value: RemediationReview) => void;

    const pendingReview = new Promise<RemediationReview>((resolve) => {
      resolveReview = resolve;
    });

    getRemediationReviewMock.mockReturnValueOnce(pendingReview);

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    expect(
      await screen.findByText("Loading remediation review..."),
    ).toBeInTheDocument();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

    const updatedFingerprint = "d".repeat(64);

    await act(async () => {
      resolveReview({
        ...review,
        review_fingerprint: updatedFingerprint,
      });

      await pendingReview;
    });

    expect(await screen.findByText(updatedFingerprint)).toBeInTheDocument();

    expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);

    expect(recordRemediationApprovalMock).not.toHaveBeenCalled();
  });

  it.each([
    ["Approve", "approved", "Approved"],
    ["Reject", "rejected", "Rejected"],
  ] as const)(
    "submits a fingerprint-bound authorization and verifies the persisted decision: %s",
    async (choice, decision, label) => {
      const reason = "Reviewed the supporting operational evidence.";

      const persistedApproval: Approval = {
        ...approval,
        decision,
        reason,
      };

      const persistedReview: RemediationReview = {
        ...review,
        approval: persistedApproval,
        approval_matches_current_review: true,
      };

      let resolveVerification!: (value: RemediationReview) => void;

      const pendingVerification = new Promise<RemediationReview>((resolve) => {
        resolveVerification = resolve;
      });

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockReturnValueOnce(pendingVerification);

      recordRemediationApprovalMock.mockResolvedValue({
        approval_id: approvalId,
      });

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: choice,
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        `  ${reason}  `,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      await waitFor(() => {
        expect(recordRemediationApprovalMock).toHaveBeenCalledWith(
          validToken,
          attemptId,
          {
            decision,
            reason,
            review_fingerprint: reviewFingerprint,
          },
          expect.any(AbortSignal),
        );
      });

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(getRemediationReviewMock).toHaveBeenNthCalledWith(
        2,
        validToken,
        attemptId,
        expect.any(AbortSignal),
      );

      const unverifiedDecision = screen.queryByRole("region", {
        name: "Authorization decision",
      });

      if (unverifiedDecision !== null) {
        expect(
          within(unverifiedDecision).queryByText(label),
        ).not.toBeInTheDocument();
      }

      await act(async () => {
        resolveVerification(persistedReview);
        await pendingVerification;
      });

      await waitFor(() => {
        const region = screen.getByRole("region", {
          name: "Authorization decision",
        });

        expect(within(region).getByText(label)).toBeInTheDocument();

        expect(region).toHaveTextContent(reason);

        expect(region).toHaveTextContent(
          "Decision matches the current review.",
        );
      });

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);
    },
  );

  it.each([
    {
      scenario: "mismatched approval identifier",
      overrides: {
        id: "00000000-0000-4000-8000-000000000001",
      },
    },
    {
      scenario: "mismatched authorization decision",
      overrides: {
        decision: "rejected",
      },
    },
    {
      scenario: "mismatched decision reason",
      overrides: {
        reason: "A different authorization reason.",
      },
    },
  ] as const)(
    "fails closed when persisted authorization verification detects a $scenario",
    async ({ overrides }) => {
      const reason = "Reviewed the supporting operational evidence.";

      const persistedApproval: Approval = {
        ...approval,
        decision: "approved",
        reason,
        ...overrides,
      };

      const persistedReview: RemediationReview = {
        ...review,
        approval: persistedApproval,
        approval_matches_current_review: true,
      };

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockResolvedValueOnce(persistedReview);

      recordRemediationApprovalMock.mockResolvedValue({
        approval_id: approvalId,
      });

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(
        await screen.findByText(
          "Unable to verify the authorization submission.",
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    },
  );

  it.each([
    [
      "missing persisted approval",
      (
        snapshot: RemediationReview,
        _persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        approval: null,
        approval_matches_current_review: null,
      }),
    ],
    [
      "mismatched review attempt identifier",
      (
        snapshot: RemediationReview,
        _persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        attempt: {
          ...snapshot.attempt,
          id: "00000000-0000-4000-8000-000000000001",
        },
      }),
    ],
    [
      "mismatched approval attempt identifier",
      (
        snapshot: RemediationReview,
        persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        approval: {
          ...persisted,
          remediation_attempt_id: "00000000-0000-4000-8000-000000000001",
        },
      }),
    ],
    [
      "mismatched approval fingerprint",
      (
        snapshot: RemediationReview,
        persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        approval: {
          ...persisted,
          review_fingerprint: previousReviewFingerprint,
        },
      }),
    ],
    [
      "changed review fingerprint",
      (
        snapshot: RemediationReview,
        _persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        review_fingerprint: previousReviewFingerprint,
      }),
    ],
    [
      "mismatched fingerprint version",
      (snapshot: RemediationReview, persisted: Approval): RemediationReview =>
        ({
          ...snapshot,
          approval: {
            ...persisted,
            fingerprint_version: 2,
          },
        }) as unknown as RemediationReview,
    ],
    [
      "approval not matching the current review",
      (
        snapshot: RemediationReview,
        _persisted: Approval,
      ): RemediationReview => ({
        ...snapshot,
        approval_matches_current_review: false,
      }),
    ],
    [
      "changed fingerprint versions in both records",
      (snapshot: RemediationReview, persisted: Approval): RemediationReview =>
        ({
          ...snapshot,
          fingerprint_version: 2,
          approval: {
            ...persisted,
            fingerprint_version: 2,
          },
        }) as unknown as RemediationReview,
    ],
  ] as const)(
    "rejects an incompatible persisted authorization snapshot: %s",
    async (_scenario, transform) => {
      const reason = "Reviewed the supporting operational evidence.";

      const persistedApproval: Approval = {
        ...approval,
        decision: "approved",
        reason,
      };

      const persistedReview: RemediationReview = {
        ...review,
        approval: persistedApproval,
        approval_matches_current_review: true,
      };

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockResolvedValueOnce(transform(persistedReview, persistedApproval));

      recordRemediationApprovalMock.mockResolvedValue({
        approval_id: approvalId,
      });

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        /Unable to verify the authorization submission\.|Invalid remediation review response\./,
      );

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    },
  );

  it.each([
    ["Approve", "approved", "Approved"],
    ["Reject", "rejected", "Rejected"],
  ] as const)(
    "prevents duplicate authorization submissions throughout recording and verification: %s",
    async (choice, decision, label) => {
      const reason = "Reviewed the supporting operational evidence.";

      const persistedApproval: Approval = {
        ...approval,
        decision,
        reason,
      };

      const persistedReview: RemediationReview = {
        ...review,
        approval: persistedApproval,
        approval_matches_current_review: true,
      };

      let resolveSubmission!: (value: { approval_id: string }) => void;

      const pendingSubmission = new Promise<{
        approval_id: string;
      }>((resolve) => {
        resolveSubmission = resolve;
      });

      let resolveVerification!: (value: RemediationReview) => void;

      const pendingVerification = new Promise<RemediationReview>((resolve) => {
        resolveVerification = resolve;
      });

      recordRemediationApprovalMock.mockReturnValueOnce(pendingSubmission);

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockReturnValueOnce(pendingVerification);

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: choice,
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.dblClick(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(
        await screen.findByText(
          "Recording and verifying authorization decision...",
        ),
      ).toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);

      expect(
        screen.queryByRole("button", {
          name: "Record decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      await act(async () => {
        resolveSubmission({
          approval_id: approvalId,
        });

        await pendingSubmission;
      });

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(
        screen.getByText("Recording and verifying authorization decision..."),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        resolveVerification(persistedReview);

        await pendingVerification;
      });

      await waitFor(() => {
        const region = screen.getByRole("region", {
          name: "Authorization decision",
        });

        expect(within(region).getByText(label)).toBeInTheDocument();

        expect(region).toHaveTextContent(
          "Decision matches the current review.",
        );
      });

      expect(
        screen.queryByText("Recording and verifying authorization decision..."),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    },
  );

  it.each([
    ["unchanged fingerprint", reviewFingerprint],
    ["changed fingerprint", previousReviewFingerprint],
  ] as const)(
    "preserves authorization submission protection across workspace navigation: %s",
    async (_scenario, returnedFingerprint) => {
      const reason = "Reviewed the supporting operational evidence.";

      let resolveSubmission!: (value: { approval_id: string }) => void;

      const pendingSubmission = new Promise<{
        approval_id: string;
      }>((resolve) => {
        resolveSubmission = resolve;
      });

      recordRemediationApprovalMock.mockReturnValueOnce(pendingSubmission);

      getRemediationReviewMock.mockResolvedValueOnce(review).mockResolvedValue({
        ...review,
        review_fingerprint: returnedFingerprint,
      });

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      await waitFor(() => {
        expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);
      });

      const submissionSignal = recordRemediationApprovalMock.mock.calls[0][3]!;

      expect(submissionSignal.aborted).toBe(false);

      await user.click(
        screen.getByRole("link", {
          name: "Back to remediation attempt",
        }),
      );

      await screen.findByRole("heading", {
        name: "Remediation attempt",
      });

      await waitFor(() => {
        expect(submissionSignal.aborted).toBe(true);
      });

      await user.click(
        await screen.findByRole("link", {
          name: "Review remediation proposal",
        }),
      );

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(
        await screen.findByText(
          "Recording and verifying authorization decision...",
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        resolveSubmission({
          approval_id: approvalId,
        });

        await pendingSubmission;
      });

      expect(
        await screen.findByText(
          "Unable to verify the authorization submission.",
        ),
      ).toBeInTheDocument();

      expect(await screen.findByText(returnedFingerprint)).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);

      await user.click(
        screen.getByRole("link", {
          name: "Back to remediation attempt",
        }),
      );

      await user.click(
        await screen.findByRole("link", {
          name: "Review remediation proposal",
        }),
      );

      expect(
        await screen.findByText(
          "Unable to verify the authorization submission.",
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
    },
  );
  it.each([
    "changed fingerprint without approval",
    "unchanged fingerprint without approval",
    "existing current approval",
    "existing historical approval",
  ] as const)(
    "safely reconciles an authorization conflict after explicit review refresh: %s",
    async (scenario) => {
      const reason = "Reviewed the supporting operational evidence.";

      const changedFingerprint =
        scenario === "changed fingerprint without approval" ||
        scenario === "existing historical approval";

      const existingApproval =
        scenario === "existing current approval" ||
        scenario === "existing historical approval";

      const refreshedReview: RemediationReview = {
        ...review,
        review_fingerprint: changedFingerprint
          ? previousReviewFingerprint
          : reviewFingerprint,
        approval: existingApproval
          ? {
              ...approval,
              decision: "approved",
              review_fingerprint: reviewFingerprint,
            }
          : null,
        approval_matches_current_review: existingApproval
          ? !changedFingerprint
          : null,
      };

      recordRemediationApprovalMock.mockRejectedValueOnce(
        new ApiError("http_error", 409),
      );

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockResolvedValueOnce(refreshedReview);

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Authorization conflict. Refresh the review before continuing.",
      );

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      if (scenario === "changed fingerprint without approval") {
        const refreshedForm = await screen.findByRole("region", {
          name: "Record authorization decision",
        });

        expect(
          within(refreshedForm).getByRole("radio", {
            name: "Approve",
          }),
        ).not.toBeChecked();

        expect(
          within(refreshedForm).getByRole("radio", {
            name: "Reject",
          }),
        ).not.toBeChecked();

        expect(
          within(refreshedForm).getByRole("textbox", {
            name: "Decision reason",
          }),
        ).toHaveValue("");

        expect(
          within(refreshedForm).getByRole("button", {
            name: "Record decision",
          }),
        ).toBeDisabled();

        expect(screen.getByText(previousReviewFingerprint)).toBeInTheDocument();

        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      } else if (existingApproval) {
        const region = await screen.findByRole("region", {
          name: "Authorization decision",
        });

        expect(within(region).getByText("Approved")).toBeInTheDocument();

        if (changedFingerprint) {
          expect(region).toHaveTextContent("Historical decision");

          expect(region).toHaveTextContent(
            "This decision must not authorize the current proposal.",
          );
        } else {
          expect(region).toHaveTextContent(
            "Decision matches the current review.",
          );
        }

        expect(
          screen.queryByRole("region", {
            name: "Record authorization decision",
          }),
        ).not.toBeInTheDocument();

        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      } else {
        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Authorization conflict. Refresh the review before continuing.",
        );

        expect(
          screen.queryByRole("region", {
            name: "Record authorization decision",
          }),
        ).not.toBeInTheDocument();

        expect(
          screen.queryByRole("region", {
            name: "Authorization decision",
          }),
        ).not.toBeInTheDocument();
      }

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    },
  );

  it("submits a new explicit authorization using only the refreshed fingerprint", async () => {
    const originalReason = "Reviewed the original operational evidence.";
    const updatedReason = "Reviewed the updated operational evidence.";

    const refreshedReview: RemediationReview = {
      ...review,
      review_fingerprint: previousReviewFingerprint,
    };

    const persistedReview: RemediationReview = {
      ...refreshedReview,
      approval: {
        ...approval,
        decision: "rejected",
        reason: updatedReason,
        review_fingerprint: previousReviewFingerprint,
      },
      approval_matches_current_review: true,
    };

    recordRemediationApprovalMock
      .mockRejectedValueOnce(new ApiError("http_error", 409))
      .mockResolvedValueOnce({
        approval_id: approvalId,
      });

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockResolvedValueOnce(refreshedReview)
      .mockResolvedValueOnce(persistedReview);

    renderResult(reviewPath);

    const user = await connectOperator();

    const originalForm = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(originalForm).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(originalForm).getByRole("textbox", {
        name: "Decision reason",
      }),
      originalReason,
    );

    await user.click(
      within(originalForm).getByRole("button", {
        name: "Record decision",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Authorization conflict. Refresh the review before continuing.",
    );

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    const refreshedForm = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(
      within(refreshedForm).getByRole("radio", {
        name: "Approve",
      }),
    ).not.toBeChecked();

    expect(
      within(refreshedForm).getByRole("textbox", {
        name: "Decision reason",
      }),
    ).toHaveValue("");

    await user.click(
      within(refreshedForm).getByRole("radio", {
        name: "Reject",
      }),
    );

    await user.type(
      within(refreshedForm).getByRole("textbox", {
        name: "Decision reason",
      }),
      updatedReason,
    );

    await user.click(
      within(refreshedForm).getByRole("button", {
        name: "Record decision",
      }),
    );

    await waitFor(() => {
      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(2);
    });

    expect(recordRemediationApprovalMock).toHaveBeenNthCalledWith(
      1,
      validToken,
      attemptId,
      {
        decision: "approved",
        reason: originalReason,
        review_fingerprint: reviewFingerprint,
      },
      expect.any(AbortSignal),
    );

    expect(recordRemediationApprovalMock).toHaveBeenNthCalledWith(
      2,
      validToken,
      attemptId,
      {
        decision: "rejected",
        reason: updatedReason,
        review_fingerprint: previousReviewFingerprint,
      },
      expect.any(AbortSignal),
    );

    const region = await screen.findByRole("region", {
      name: "Authorization decision",
    });

    expect(within(region).getByText("Rejected")).toBeInTheDocument();

    expect(region).toHaveTextContent(updatedReason);

    expect(region).toHaveTextContent("Decision matches the current review.");

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(2);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
  });

  it("retains authorization conflict protection when review reconciliation fails", async () => {
    recordRemediationApprovalMock.mockRejectedValueOnce(
      new ApiError("http_error", 409),
    );

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockRejectedValueOnce(
        new Error("Sensitive internal reconciliation failure"),
      )
      .mockResolvedValueOnce({
        ...review,
        review_fingerprint: previousReviewFingerprint,
      });

    renderResult(reviewPath);

    const user = await connectOperator();

    const form = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(form).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(form).getByRole("textbox", {
        name: "Decision reason",
      }),
      "Reviewed the supporting operational evidence.",
    );

    await user.click(
      within(form).getByRole("button", {
        name: "Record decision",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Authorization conflict. Refresh the review before continuing.",
    );

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load remediation review.",
    );

    expect(
      screen.queryByText("Sensitive internal reconciliation failure"),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    const refreshedForm = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    expect(
      within(refreshedForm).getByRole("button", {
        name: "Record decision",
      }),
    ).toBeDisabled();

    expect(
      within(refreshedForm).getByRole("textbox", {
        name: "Decision reason",
      }),
    ).toHaveValue("");

    expect(screen.getByText(previousReviewFingerprint)).toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
  });

  it("does not treat a verification GET conflict as a rejected authorization POST", async () => {
    recordRemediationApprovalMock.mockResolvedValueOnce({
      approval_id: approvalId,
    });

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockRejectedValueOnce(new ApiError("http_error", 409))
      .mockResolvedValue({
        ...review,
        review_fingerprint: previousReviewFingerprint,
      });

    renderResult(reviewPath);

    const user = await connectOperator();

    const form = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(form).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(form).getByRole("textbox", {
        name: "Decision reason",
      }),
      "Reviewed the supporting operational evidence.",
    );

    await user.click(
      within(form).getByRole("button", {
        name: "Record decision",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Remediation attempt is not eligible for review.",
    );

    expect(
      screen.queryByText(
        "Authorization conflict. Refresh the review before continuing.",
      ),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);

    await user.click(
      screen.getByRole("link", {
        name: "Back to remediation attempt",
      }),
    );

    await user.click(
      await screen.findByRole("link", {
        name: "Review remediation proposal",
      }),
    );

    expect(
      await screen.findByText("Unable to verify the authorization submission."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    await waitFor(() => {
      expect(getRemediationReviewMock).toHaveBeenCalledTimes(4);
    });

    expect(
      await screen.findByText("Unable to verify the authorization submission."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);
  });

  it.each([
    "missing approval with unchanged fingerprint",
    "missing approval with changed fingerprint",
    "existing current rejection",
    "existing historical approval",
  ] as const)(
    "safely recovers uncertain authorization submissions through read-only retrieval: %s",
    async (scenario) => {
      const originalReason = "Reviewed the original operational evidence.";

      const persistedReason =
        "Decision recorded independently of the submission response.";

      const changedFingerprint =
        scenario === "missing approval with changed fingerprint" ||
        scenario === "existing historical approval";

      const existingApproval =
        scenario === "existing current rejection" ||
        scenario === "existing historical approval";

      const refreshedReview: RemediationReview = {
        ...review,
        review_fingerprint: changedFingerprint
          ? previousReviewFingerprint
          : reviewFingerprint,
        approval: existingApproval
          ? {
              ...approval,
              decision: changedFingerprint ? "approved" : "rejected",
              reason: persistedReason,
              review_fingerprint: reviewFingerprint,
            }
          : null,
        approval_matches_current_review: existingApproval
          ? !changedFingerprint
          : null,
      };

      let resolveRefresh!: (value: RemediationReview) => void;

      const pendingRefresh = new Promise<RemediationReview>((resolve) => {
        resolveRefresh = resolve;
      });

      recordRemediationApprovalMock.mockRejectedValueOnce(
        new Error("Sensitive internal authorization transport failure"),
      );

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockReturnValueOnce(pendingRefresh);

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        originalReason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to verify the authorization submission.",
      );

      expect(
        screen.queryByText(
          "Sensitive internal authorization transport failure",
        ),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(
        await screen.findByText("Loading remediation review..."),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      await act(async () => {
        resolveRefresh(refreshedReview);
        await pendingRefresh;
      });

      if (existingApproval) {
        const region = await screen.findByRole("region", {
          name: "Authorization decision",
        });

        expect(
          within(region).getByText(
            changedFingerprint ? "Approved" : "Rejected",
          ),
        ).toBeInTheDocument();

        expect(region).toHaveTextContent(persistedReason);

        expect(
          await screen.findByText(
            "A persisted authorization decision was retrieved. The original submission outcome remains unconfirmed.",
          ),
        ).toBeInTheDocument();

        if (changedFingerprint) {
          expect(region).toHaveTextContent("Historical decision");

          expect(region).toHaveTextContent(
            "This decision must not authorize the current proposal.",
          );
        } else {
          expect(region).toHaveTextContent(
            "Decision matches the current review.",
          );
        }
      } else {
        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Unable to verify the authorization submission.",
        );

        expect(
          screen.queryByRole("region", {
            name: "Authorization decision",
          }),
        ).not.toBeInTheDocument();
      }

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    },
  );

  it.each([
    "incorrect remediation attempt",
    "incorrect approval attempt",
    "inconsistent approval fingerprint",
    "unsupported fingerprint version",
  ] as const)(
    "rejects invalid uncertain authorization recovery snapshots: %s",
    async (scenario) => {
      const differentAttemptId = "00000000-0000-4000-8000-000000000001";

      const persistedApproval: Approval = {
        ...approval,
        decision: "approved",
      };

      const persistedReview: RemediationReview = {
        ...review,
        approval: persistedApproval,
        approval_matches_current_review: true,
      };

      let invalidReview: RemediationReview = persistedReview;

      if (scenario === "incorrect remediation attempt") {
        invalidReview = {
          ...persistedReview,
          attempt: {
            ...persistedReview.attempt,
            id: differentAttemptId,
          },
          approval: {
            ...persistedApproval,
            remediation_attempt_id: differentAttemptId,
          },
        };
      } else if (scenario === "incorrect approval attempt") {
        invalidReview = {
          ...persistedReview,
          approval: {
            ...persistedApproval,
            remediation_attempt_id: differentAttemptId,
          },
        };
      } else if (scenario === "inconsistent approval fingerprint") {
        invalidReview = {
          ...persistedReview,
          approval: {
            ...persistedApproval,
            review_fingerprint: previousReviewFingerprint,
          },
        };
      } else {
        invalidReview = {
          ...persistedReview,
          fingerprint_version: 2,
          approval: {
            ...persistedApproval,
            fingerprint_version: 2,
          },
        } as unknown as RemediationReview;
      }

      recordRemediationApprovalMock.mockRejectedValueOnce(
        new Error("Sensitive authorization transport failure"),
      );

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockResolvedValueOnce(invalidReview)
        .mockResolvedValueOnce(persistedReview);

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        "Reviewed the supporting operational evidence.",
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to verify the authorization submission.",
      );

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to verify the authorization submission.",
      );

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      const recoveredDecision = await screen.findByRole("region", {
        name: "Authorization decision",
      });

      expect(
        within(recoveredDecision).getByText("Approved"),
      ).toBeInTheDocument();

      expect(
        screen.getByText(
          "A persisted authorization decision was retrieved. The original submission outcome remains unconfirmed.",
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
    },
  );

  it("recovers an acknowledged authorization after verification failure without repeating the POST", async () => {
    const reason = "Reviewed the supporting operational evidence.";

    const persistedReview: RemediationReview = {
      ...review,
      approval: {
        ...approval,
        decision: "approved",
        reason,
      },
      approval_matches_current_review: true,
    };

    recordRemediationApprovalMock.mockResolvedValueOnce({
      approval_id: approvalId,
    });

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockRejectedValueOnce(
        new Error("Sensitive internal verification failure"),
      )
      .mockResolvedValueOnce(persistedReview)
      .mockResolvedValueOnce(persistedReview)
      .mockResolvedValueOnce(persistedReview)
      .mockResolvedValueOnce(review);

    renderResult(reviewPath);

    const user = await connectOperator();

    const form = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(form).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(form).getByRole("textbox", {
        name: "Decision reason",
      }),
      reason,
    );

    await user.click(
      within(form).getByRole("button", {
        name: "Record decision",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load remediation review.",
    );

    expect(
      screen.queryByText("Sensitive internal verification failure"),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    const recoveredDecision = await screen.findByRole("region", {
      name: "Authorization decision",
    });

    expect(within(recoveredDecision).getByText("Approved")).toBeInTheDocument();

    expect(recoveredDecision).toHaveTextContent(reason);

    expect(
      screen.getByText(
        "A persisted authorization decision was retrieved. The original submission outcome remains unconfirmed.",
      ),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("link", {
        name: "Back to remediation attempt",
      }),
    );

    await user.click(
      await screen.findByRole("link", {
        name: "Review remediation proposal",
      }),
    );

    expect(
      await screen.findByText("Unable to verify the authorization submission."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    expect(
      await screen.findByRole("region", {
        name: "Authorization decision",
      }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    expect(
      await screen.findByText("Unable to verify the authorization submission."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(6);
  });

  it.each(["pending POST", "pending verification GET"] as const)(
    "cancels authorization operations on operator disconnection: %s",
    async (phase) => {
      const reason = "Reviewed the supporting operational evidence.";

      const persistedReview: RemediationReview = {
        ...review,
        approval: {
          ...approval,
          decision: "approved",
          reason,
        },
        approval_matches_current_review: true,
      };

      let resolveSubmission!: (value: { approval_id: string }) => void;

      const pendingSubmission = new Promise<{
        approval_id: string;
      }>((resolve) => {
        resolveSubmission = resolve;
      });

      let resolveVerification!: (value: RemediationReview) => void;

      const pendingVerification = new Promise<RemediationReview>((resolve) => {
        resolveVerification = resolve;
      });

      getRemediationReviewMock.mockResolvedValueOnce(review);

      if (phase === "pending POST") {
        recordRemediationApprovalMock.mockReturnValueOnce(pendingSubmission);
      } else {
        recordRemediationApprovalMock.mockResolvedValueOnce({
          approval_id: approvalId,
        });

        getRemediationReviewMock.mockReturnValueOnce(pendingVerification);
      }

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      await waitFor(() => {
        expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);
      });

      expect(
        await screen.findByText(
          "Recording and verifying authorization decision...",
        ),
      ).toBeInTheDocument();

      const submissionSignal = recordRemediationApprovalMock.mock.calls[0][3]!;

      expect(submissionSignal.aborted).toBe(false);

      if (phase === "pending verification GET") {
        await waitFor(() => {
          expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
        });
      }

      const verificationSignal =
        phase === "pending verification GET"
          ? getRemediationReviewMock.mock.calls[1][2]!
          : null;

      if (verificationSignal !== null) {
        expect(verificationSignal.aborted).toBe(false);
      }

      await user.click(
        screen.getByRole("button", {
          name: /disconnect/i,
        }),
      );

      await waitFor(() => {
        expect(submissionSignal.aborted).toBe(true);
      });

      if (verificationSignal !== null) {
        await waitFor(() => {
          expect(verificationSignal.aborted).toBe(true);
        });
      }

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      await act(async () => {
        if (phase === "pending POST") {
          resolveSubmission({
            approval_id: approvalId,
          });

          await pendingSubmission;
        } else {
          resolveVerification(persistedReview);

          await pendingVerification;
        }
      });

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      expect(screen.queryByText(reason)).not.toBeInTheDocument();

      expect(
        screen.queryByText("Recording and verifying authorization decision..."),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(
        phase === "pending POST" ? 1 : 2,
      );
    },
  );

  it.each(["authorization POST", "verification GET"] as const)(
    "invalidates the operator session after unauthorized authorization operations: %s",
    async (phase) => {
      const reason = "Reviewed the supporting operational evidence.";

      getRemediationReviewMock.mockResolvedValueOnce(review);

      if (phase === "authorization POST") {
        recordRemediationApprovalMock.mockRejectedValueOnce(
          new ApiError("http_error", 401),
        );
      } else {
        recordRemediationApprovalMock.mockResolvedValueOnce({
          approval_id: approvalId,
        });

        getRemediationReviewMock.mockRejectedValueOnce(
          new ApiError("http_error", 401),
        );
      }

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        reason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      await waitFor(() => {
        expect(
          screen.queryByRole("button", {
            name: /disconnect/i,
          }),
        ).not.toBeInTheDocument();
      });

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      expect(screen.queryByText(reason)).not.toBeInTheDocument();

      expect(
        screen.queryByText("Recording and verifying authorization decision..."),
      ).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock.mock.calls[0][3]!.aborted).toBe(
        true,
      );

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(
        phase === "authorization POST" ? 1 : 2,
      );
    },
  );

  it.each([
    "uncertain submission recovery",
    "conflict reconciliation",
  ] as const)(
    "isolates cancelled authorization recovery from a newly connected session: %s",
    async (phase) => {
      const originalReason = "Reviewed the original operational evidence.";

      const persistedReason =
        "Authorization from the previous operator session.";

      const persistedReview: RemediationReview = {
        ...review,
        approval: {
          ...approval,
          decision: "approved",
          reason: persistedReason,
        },
        approval_matches_current_review: true,
      };

      const freshReview: RemediationReview = {
        ...review,
        review_fingerprint: previousReviewFingerprint,
      };

      let resolveRecovery!: (value: RemediationReview) => void;

      const pendingRecovery = new Promise<RemediationReview>((resolve) => {
        resolveRecovery = resolve;
      });

      recordRemediationApprovalMock.mockRejectedValueOnce(
        phase === "conflict reconciliation"
          ? new ApiError("http_error", 409)
          : new Error("Sensitive authorization transport failure"),
      );

      getRemediationReviewMock
        .mockResolvedValueOnce(review)
        .mockReturnValueOnce(pendingRecovery)
        .mockResolvedValueOnce(freshReview);

      renderResult(reviewPath);

      const user = await connectOperator();

      const form = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      await user.click(
        within(form).getByRole("radio", {
          name: "Approve",
        }),
      );

      await user.type(
        within(form).getByRole("textbox", {
          name: "Decision reason",
        }),
        originalReason,
      );

      await user.click(
        within(form).getByRole("button", {
          name: "Record decision",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        phase === "conflict reconciliation"
          ? "Authorization conflict. Refresh the review before continuing."
          : "Unable to verify the authorization submission.",
      );

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      await waitFor(() => {
        expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
      });

      expect(
        await screen.findByText("Loading remediation review..."),
      ).toBeInTheDocument();

      const recoverySignal = getRemediationReviewMock.mock.calls[1][2]!;

      expect(recoverySignal.aborted).toBe(false);

      await user.click(
        screen.getByRole("button", {
          name: /disconnect/i,
        }),
      );

      await waitFor(() => {
        expect(recoverySignal.aborted).toBe(true);
      });

      expect(
        screen.queryByRole("region", {
          name: "Authorization decision",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Record authorization decision",
        }),
      ).not.toBeInTheDocument();

      await connectOperator();

      const freshForm = await screen.findByRole("region", {
        name: "Record authorization decision",
      });

      expect(screen.getByText(previousReviewFingerprint)).toBeInTheDocument();

      expect(
        within(freshForm).getByRole("textbox", {
          name: "Decision reason",
        }),
      ).toHaveValue("");

      expect(
        within(freshForm).getByRole("button", {
          name: "Record decision",
        }),
      ).toBeDisabled();

      await act(async () => {
        resolveRecovery(persistedReview);

        await pendingRecovery;
      });

      const currentForm = screen.getByRole("region", {
        name: "Record authorization decision",
      });

      expect(
        within(currentForm).getByRole("radio", {
          name: "Approve",
        }),
      ).not.toBeChecked();

      expect(
        within(currentForm).getByRole("radio", {
          name: "Reject",
        }),
      ).not.toBeChecked();

      expect(
        within(currentForm).getByRole("textbox", {
          name: "Decision reason",
        }),
      ).toHaveValue("");

      expect(
        within(currentForm).getByRole("button", {
          name: "Record decision",
        }),
      ).toBeDisabled();

      expect(screen.getByText(previousReviewFingerprint)).toBeInTheDocument();

      expect(screen.queryByText(reviewFingerprint)).not.toBeInTheDocument();

      expect(screen.queryByText(persistedReason)).not.toBeInTheDocument();

      expect(screen.queryByText(originalReason)).not.toBeInTheDocument();

      expect(screen.queryByRole("alert")).not.toBeInTheDocument();

      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

      expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
    },
  );

  it("blocks synchronous duplicate authorization events before the next render", async () => {
    const reason = "Reviewed the supporting operational evidence.";

    const persistedReview: RemediationReview = {
      ...review,
      approval: {
        ...approval,
        decision: "approved",
        reason,
      },
      approval_matches_current_review: true,
    };

    let resolveSubmission!: (value: { approval_id: string }) => void;

    const pendingSubmission = new Promise<{
      approval_id: string;
    }>((resolve) => {
      resolveSubmission = resolve;
    });

    recordRemediationApprovalMock.mockReturnValueOnce(pendingSubmission);

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockResolvedValueOnce(persistedReview);

    renderResult(reviewPath);

    const user = await connectOperator();

    const form = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(form).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(form).getByRole("textbox", {
        name: "Decision reason",
      }),
      reason,
    );

    const button = within(form).getByRole("button", {
      name: "Record decision",
    });

    expect(button).toBeEnabled();

    act(() => {
      button.click();
      button.click();
    });

    await waitFor(() => {
      expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);
    });

    expect(
      await screen.findByText(
        "Recording and verifying authorization decision...",
      ),
    ).toBeInTheDocument();

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveSubmission({
        approval_id: approvalId,
      });

      await pendingSubmission;
    });

    const region = await screen.findByRole("region", {
      name: "Authorization decision",
    });

    expect(within(region).getByText("Approved")).toBeInTheDocument();

    expect(region).toHaveTextContent("Decision matches the current review.");

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
  });

  it("retains conflict protection when the refreshed fingerprint version is incompatible", async () => {
    const incompatibleReview = {
      ...review,
      review_fingerprint: previousReviewFingerprint,
      fingerprint_version: 2,
    } as unknown as RemediationReview;

    const compatibleReview: RemediationReview = {
      ...review,
      review_fingerprint: previousReviewFingerprint,
    };

    recordRemediationApprovalMock.mockRejectedValueOnce(
      new ApiError("http_error", 409),
    );

    getRemediationReviewMock
      .mockResolvedValueOnce(review)
      .mockResolvedValueOnce(incompatibleReview)
      .mockResolvedValueOnce(compatibleReview);

    renderResult(reviewPath);

    const user = await connectOperator();

    const form = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    await user.click(
      within(form).getByRole("radio", {
        name: "Approve",
      }),
    );

    await user.type(
      within(form).getByRole("textbox", {
        name: "Decision reason",
      }),
      "Reviewed the supporting operational evidence.",
    );

    await user.click(
      within(form).getByRole("button", {
        name: "Record decision",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Authorization conflict. Refresh the review before continuing.",
    );

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    await waitFor(() => {
      expect(getRemediationReviewMock).toHaveBeenCalledTimes(2);
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Authorization conflict. Refresh the review before continuing.",
    );

    expect(
      screen.queryByRole("region", {
        name: "Authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Record authorization decision",
      }),
    ).not.toBeInTheDocument();

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    await user.click(
      screen.getByRole("button", {
        name: "Refresh review",
      }),
    );

    const refreshedForm = await screen.findByRole("region", {
      name: "Record authorization decision",
    });

    expect(
      within(refreshedForm).getByRole("button", {
        name: "Record decision",
      }),
    ).toBeDisabled();

    expect(
      within(refreshedForm).getByRole("textbox", {
        name: "Decision reason",
      }),
    ).toHaveValue("");

    expect(recordRemediationApprovalMock).toHaveBeenCalledTimes(1);

    expect(getRemediationReviewMock).toHaveBeenCalledTimes(3);
  });
});

describe("Remediation execution initiation", () => {
  const reviewPath = `/remediation/${attemptId}/review`;

  const executionId = "9c83da31-5f1c-4c12-a2c8-712ae2983bcd";

  const authorizedReview: RemediationReview = {
    ...review,
    investigation: {
      ...investigation,
      incident_context: {
        ...investigation.incident_context,
        fault_state: {
          instance_id: "ac83da31-5f1c-4c12-a2c8-712ae2983bcd",
          generation: 3,
          mode: "error_rate",
          changed_at: "2026-12-09T04:50:00Z",
        },
      },
    },
    approval,
    approval_matches_current_review: true,
  };

  const existingExecution: RemediationExecution = {
    id: executionId,
    remediation_attempt_id: attemptId,
    approval_id: approvalId,
    operator_id: "local-operator",
    status: "pending",
    plan_snapshot: planned.plan,
    changes_state: true,
    requires_approval: true,
    action_results: [],
    verification_result: null,
    error_code: null,
    created_at: "2026-12-09T04:57:00Z",
    started_at: null,
    acknowledgement_received_at: null,
    finished_at: null,
  };

  const confirmationLabel =
    "I confirm execution of the reviewed remediation plan.";

  it("does not check execution records without authentication", async () => {
    renderResult(reviewPath);

    expect(
      await screen.findByRole("heading", {
        name: "Remediation review",
      }),
    ).toBeInTheDocument();

    expect(getRemediationExecutionForAttemptMock).not.toHaveBeenCalled();

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it("requires explicit confirmation after checking execution availability", async () => {
    getRemediationReviewMock.mockResolvedValue(authorizedReview);

    renderResult(reviewPath);

    const user = await connectOperator();

    expect(
      await screen.findByText("No existing execution found."),
    ).toBeInTheDocument();

    expect(getRemediationExecutionForAttemptMock).toHaveBeenCalledTimes(1);

    expect(getRemediationExecutionForAttemptMock).toHaveBeenCalledWith(
      validToken,
      attemptId,
      expect.any(AbortSignal),
    );

    const region = screen.getByRole("region", {
      name: "Execution initiation",
    });

    expect(region).toHaveTextContent(
      "Final execution eligibility is determined by the backend.",
    );

    const confirmation = within(region).getByRole("checkbox", {
      name: confirmationLabel,
    });

    expect(confirmation).not.toBeChecked();

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();

    await user.click(confirmation);

    expect(confirmation).toBeChecked();

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it.each([
    [
      "missing approval",
      {
        ...authorizedReview,
        approval: null,
        approval_matches_current_review: null,
      },
    ],
    [
      "rejected approval",
      {
        ...authorizedReview,
        approval: {
          ...approval,
          decision: "rejected",
        },
      },
    ],
    [
      "historical approval",
      {
        ...authorizedReview,
        approval: {
          ...approval,
          review_fingerprint: previousReviewFingerprint,
        },
        approval_matches_current_review: false,
      },
    ],
    [
      "missing historical fault binding",
      {
        ...authorizedReview,
        investigation,
      },
    ],
  ] as const)(
    "prevents execution confirmation with %s",
    async (_scenario, snapshot) => {
      getRemediationReviewMock.mockResolvedValue(snapshot);

      renderResult(reviewPath);

      await connectOperator();

      const region = await screen.findByRole("region", {
        name: "Execution initiation",
      });

      expect(region).toHaveTextContent(
        "Execution confirmation is unavailable.",
      );

      expect(
        within(region).queryByRole("checkbox", {
          name: confirmationLabel,
        }),
      ).not.toBeInTheDocument();

      expect(getRemediationExecutionForAttemptMock).not.toHaveBeenCalled();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    },
  );

  it("prevents confirmation while checking execution availability", async () => {
    getRemediationReviewMock.mockResolvedValue(authorizedReview);

    getRemediationExecutionForAttemptMock.mockImplementation(
      () => new Promise<RemediationExecution>(() => {}),
    );

    renderResult(reviewPath);

    await connectOperator();

    expect(
      await screen.findByText("Checking existing execution..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("checkbox", {
        name: confirmationLabel,
      }),
    ).not.toBeInTheDocument();

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it.each([
    existingExecution,
    {
      ...existingExecution,
      status: "blocked",
      error_code: "execution_blocked",
      finished_at: "2026-12-09T04:57:01Z",
    } satisfies RemediationExecution,
  ])(
    "prevents another execution when a $status execution exists",
    async (execution) => {
      getRemediationReviewMock.mockResolvedValue(authorizedReview);

      getRemediationExecutionForAttemptMock.mockResolvedValue(execution);

      renderResult(reviewPath);

      await connectOperator();

      expect(
        await screen.findByText(
          "An execution already exists for this remediation attempt.",
        ),
      ).toBeInTheDocument();

      const region = screen.getByRole("region", {
        name: "Execution initiation",
      });

      expect(region).toHaveTextContent(executionId);

      expect(
        within(region).queryByRole("checkbox", {
          name: confirmationLabel,
        }),
      ).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    },
  );

  it.each([
    new ApiError("http_error", 503),
    new ApiError("network_error"),
    new ApiError("invalid_response"),
  ])(
    "fails closed when execution availability cannot be verified: %s",
    async (error) => {
      getRemediationReviewMock.mockResolvedValue(authorizedReview);

      getRemediationExecutionForAttemptMock.mockRejectedValue(error);

      renderResult(reviewPath);

      await connectOperator();

      expect(
        await screen.findByText("Unable to verify existing execution records."),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("checkbox", {
          name: confirmationLabel,
        }),
      ).not.toBeInTheDocument();

      expect(getRemediationExecutionForAttemptMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    },
  );

  describe("Execution submission", () => {
    const persistedExecution: RemediationExecution = {
      ...existingExecution,
      status: "blocked",
      error_code: "execution_blocked",
      finished_at: "2026-12-09T04:57:01Z",
    };

    const executionButtonName = "Execute remediation";

    const submittingMessage = "Submitting and verifying execution...";

    const uncertainMessage = "Unable to verify the execution submission.";

    async function openExecutionConfirmation() {
      getRemediationReviewMock.mockResolvedValue(authorizedReview);

      renderResult(reviewPath);

      const user = await connectOperator();

      await screen.findByText("No existing execution found.");

      return user;
    }

    async function confirmExecution() {
      const user = await openExecutionConfirmation();

      await user.click(
        screen.getByRole("checkbox", {
          name: confirmationLabel,
        }),
      );

      return user;
    }

    it("requires explicit confirmation before enabling execution", async () => {
      const user = await openExecutionConfirmation();

      const button = screen.getByRole("button", {
        name: executionButtonName,
      });

      const confirmation = screen.getByRole("checkbox", {
        name: confirmationLabel,
      });

      expect(button).toBeDisabled();

      await user.click(button);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();

      await user.click(confirmation);

      expect(button).toBeEnabled();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();

      await user.click(confirmation);

      expect(button).toBeDisabled();
    });

    it("submits a fingerprint-bound request and verifies the persisted execution", async () => {
      createRemediationExecutionMock.mockResolvedValue({
        execution_id: executionId,
      });

      getRemediationExecutionMock.mockResolvedValue(persistedExecution);

      const user = await confirmExecution();

      await user.click(
        screen.getByRole("button", {
          name: executionButtonName,
        }),
      );

      expect(
        await screen.findByText("Persisted execution verified."),
      ).toBeInTheDocument();

      expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).toHaveBeenCalledWith(
        validToken,
        attemptId,
        {
          review_fingerprint: reviewFingerprint,
        },
        expect.any(AbortSignal),
      );

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(getRemediationExecutionMock).toHaveBeenCalledWith(
        validToken,
        executionId,
        expect.any(AbortSignal),
      );

      const region = screen.getByRole("region", {
        name: "Execution initiation",
      });

      expect(region).toHaveTextContent(executionId);

      expect(region).toHaveTextContent("blocked");

      expect(
        within(region).queryByRole("button", {
          name: executionButtonName,
        }),
      ).not.toBeInTheDocument();
    });

    it("prevents synchronous duplicate execution submissions", async () => {
      createRemediationExecutionMock.mockImplementation(
        () => new Promise<{ execution_id: string }>(() => {}),
      );

      await confirmExecution();

      const button = screen.getByRole("button", {
        name: executionButtonName,
      });

      act(() => {
        button.click();
        button.click();
      });

      expect(await screen.findByText(submittingMessage)).toBeInTheDocument();

      expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(getRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("does not present an execution as verified while persisted retrieval is pending", async () => {
      createRemediationExecutionMock.mockResolvedValue({
        execution_id: executionId,
      });

      getRemediationExecutionMock.mockImplementation(
        () => new Promise<RemediationExecution>(() => {}),
      );

      const user = await confirmExecution();

      await user.click(
        screen.getByRole("button", {
          name: executionButtonName,
        }),
      );

      await waitFor(() => {
        expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);
      });

      expect(screen.getByText(submittingMessage)).toBeInTheDocument();

      expect(
        screen.queryByText("Persisted execution verified."),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("button", {
          name: executionButtonName,
        }),
      ).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);
    });

    it.each([
      [
        "mismatched execution identifier",
        {
          ...persistedExecution,
          id: "00000000-0000-4000-8000-000000000001",
        },
      ],
      [
        "mismatched remediation attempt identifier",
        {
          ...persistedExecution,
          remediation_attempt_id: "00000000-0000-4000-8000-000000000001",
        },
      ],
      [
        "mismatched approval identifier",
        {
          ...persistedExecution,
          approval_id: "00000000-0000-4000-8000-000000000001",
        },
      ],
      [
        "mismatched persisted plan",
        {
          ...persistedExecution,
          plan_snapshot: {
            ...persistedExecution.plan_snapshot,
            summary: "A different remediation proposal.",
          },
        },
      ],
      [
        "mismatched state-change classification",
        {
          ...persistedExecution,
          changes_state: false,
        },
      ],
      [
        "mismatched approval classification",
        {
          ...persistedExecution,
          requires_approval: false,
        },
      ],
    ] as const)(
      "fails closed when verification detects %s",
      async (_scenario, execution) => {
        createRemediationExecutionMock.mockResolvedValue({
          execution_id: executionId,
        });

        getRemediationExecutionMock.mockResolvedValue(execution);

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        expect(await screen.findByText(uncertainMessage)).toBeInTheDocument();

        expect(
          screen.queryByText("Persisted execution verified."),
        ).not.toBeInTheDocument();

        expect(
          screen.queryByRole("button", {
            name: executionButtonName,
          }),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);
      },
    );

    it.each([
      new ApiError("network_error"),
      new ApiError("http_error", 409),
      new ApiError("http_error", 503),
    ])(
      "prevents repeated submissions after an execution request failure: %s",
      async (error) => {
        createRemediationExecutionMock.mockRejectedValue(error);

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        expect(await screen.findByText(uncertainMessage)).toBeInTheDocument();

        expect(
          screen.queryByRole("button", {
            name: executionButtonName,
          }),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

        expect(getRemediationExecutionMock).not.toHaveBeenCalled();
      },
    );

    it("retains submission protection when read-only recovery finds no execution", async () => {
      createRemediationExecutionMock.mockRejectedValue(
        new ApiError("network_error"),
      );

      const user = await confirmExecution();

      await user.click(
        screen.getByRole("button", {
          name: executionButtonName,
        }),
      );

      await screen.findByText(uncertainMessage);

      await user.click(
        screen.getByRole("button", {
          name: "Refresh execution record",
        }),
      );

      expect(
        await screen.findByText("No persisted execution could be confirmed."),
      ).toBeInTheDocument();

      expect(getRemediationExecutionForAttemptMock).toHaveBeenCalledTimes(2);

      expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(
        screen.queryByRole("button", {
          name: executionButtonName,
        }),
      ).not.toBeInTheDocument();
    });

    it("recovers an uncertain submission through read-only execution retrieval", async () => {
      createRemediationExecutionMock.mockResolvedValue({
        execution_id: executionId,
      });

      getRemediationExecutionMock.mockRejectedValue(
        new ApiError("network_error"),
      );

      const user = await confirmExecution();

      await user.click(
        screen.getByRole("button", {
          name: executionButtonName,
        }),
      );

      await screen.findByText(uncertainMessage);

      getRemediationExecutionForAttemptMock.mockResolvedValue(
        persistedExecution,
      );

      await user.click(
        screen.getByRole("button", {
          name: "Refresh execution record",
        }),
      );

      expect(
        await screen.findByText(
          "A persisted execution was retrieved. The original submission outcome remains unconfirmed.",
        ),
      ).toBeInTheDocument();

      const region = screen.getByRole("region", {
        name: "Execution initiation",
      });

      expect(region).toHaveTextContent(executionId);

      expect(region).toHaveTextContent("blocked");

      expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(getRemediationExecutionForAttemptMock).toHaveBeenCalledTimes(2);

      expect(
        within(region).queryByRole("button", {
          name: executionButtonName,
        }),
      ).not.toBeInTheDocument();
    });
    it.each([false, true])(
      "preserves execution submission protection across navigation with changed fingerprint: %s",
      async (changedFingerprint) => {
        let resolveSubmission!: (response: { execution_id: string }) => void;

        createRemediationExecutionMock.mockImplementationOnce(
          () =>
            new Promise((resolve) => {
              resolveSubmission = resolve;
            }),
        );

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        await screen.findByText(submittingMessage);

        const signal = createRemediationExecutionMock.mock.calls[0][3];

        await user.click(
          screen.getByRole("link", {
            name: "Back to remediation attempt",
          }),
        );

        expect(signal?.aborted).toBe(true);

        await act(async () => {
          resolveSubmission({
            execution_id: executionId,
          });
        });

        if (changedFingerprint) {
          getRemediationReviewMock.mockResolvedValue({
            ...authorizedReview,
            review_fingerprint: previousReviewFingerprint,
            approval: {
              ...approval,
              review_fingerprint: previousReviewFingerprint,
            },
          });
        }

        await user.click(
          await screen.findByRole("link", {
            name: "Review remediation proposal",
          }),
        );

        expect(await screen.findByText(uncertainMessage)).toBeInTheDocument();

        expect(
          screen.queryByRole("button", {
            name: executionButtonName,
          }),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

        expect(getRemediationExecutionMock).not.toHaveBeenCalled();
      },
    );

    it.each(["submission", "verification"] as const)(
      "invalidates the operator session after unauthorized execution %s",
      async (stage) => {
        if (stage === "submission") {
          createRemediationExecutionMock.mockRejectedValue(
            new ApiError("http_error", 401),
          );
        } else {
          createRemediationExecutionMock.mockResolvedValue({
            execution_id: executionId,
          });

          getRemediationExecutionMock.mockRejectedValue(
            new ApiError("http_error", 401),
          );
        }

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        expect(
          await screen.findByRole("button", {
            name: "Connect",
          }),
        ).toBeInTheDocument();

        expect(
          screen.queryByRole("region", {
            name: "Execution initiation",
          }),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);
      },
    );

    it("invalidates the operator session after unauthorized execution availability retrieval", async () => {
      let rejectAvailability!: (error: unknown) => void;

      getRemediationReviewMock.mockResolvedValue(authorizedReview);

      getRemediationExecutionForAttemptMock.mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectAvailability = reject;
          }),
      );

      renderResult(reviewPath);

      await connectOperator();

      await screen.findByText("Checking existing execution...");

      await act(async () => {
        rejectAvailability(new ApiError("http_error", 401));
      });

      expect(
        await screen.findByRole("button", {
          name: "Connect",
        }),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Execution initiation",
        }),
      ).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it.each(["submission", "verification"] as const)(
      "isolates cancelled execution %s from a newly connected session",
      async (stage) => {
        let completeRequest!: () => void;

        if (stage === "submission") {
          createRemediationExecutionMock.mockImplementationOnce(
            () =>
              new Promise((resolve) => {
                completeRequest = () =>
                  resolve({
                    execution_id: executionId,
                  });
              }),
          );
        } else {
          createRemediationExecutionMock.mockResolvedValue({
            execution_id: executionId,
          });

          getRemediationExecutionMock.mockImplementationOnce(
            () =>
              new Promise((resolve) => {
                completeRequest = () => resolve(persistedExecution);
              }),
          );
        }

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        await screen.findByText(submittingMessage);

        if (stage === "verification") {
          await waitFor(() => {
            expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);
          });
        }

        const signal =
          stage === "submission"
            ? createRemediationExecutionMock.mock.calls[0][3]
            : getRemediationExecutionMock.mock.calls[0][2];

        await user.click(
          screen.getByRole("button", {
            name: /disconnect/i,
          }),
        );

        expect(signal?.aborted).toBe(true);

        expect(
          screen.queryByRole("region", {
            name: "Execution initiation",
          }),
        ).not.toBeInTheDocument();

        await connectOperator();

        await screen.findByText("No existing execution found.");

        await act(async () => {
          completeRequest();
        });

        expect(
          screen.getByRole("checkbox", {
            name: confirmationLabel,
          }),
        ).not.toBeChecked();

        expect(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        ).toBeDisabled();

        expect(
          screen.queryByText("Persisted execution verified."),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);

        expect(getRemediationExecutionMock).toHaveBeenCalledTimes(
          stage === "submission" ? 0 : 1,
        );
      },
    );

    it("cancels execution availability retrieval on disconnection", async () => {
      getRemediationReviewMock.mockResolvedValue(authorizedReview);

      getRemediationExecutionForAttemptMock.mockImplementationOnce(
        () => new Promise<RemediationExecution>(() => {}),
      );

      renderResult(reviewPath);

      const user = await connectOperator();

      await screen.findByText("Checking existing execution...");

      const signal = getRemediationExecutionForAttemptMock.mock.calls[0][2];

      await user.click(
        screen.getByRole("button", {
          name: /disconnect/i,
        }),
      );

      expect(signal?.aborted).toBe(true);

      expect(
        screen.queryByRole("region", {
          name: "Execution initiation",
        }),
      ).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it.each([
      [
        "incorrect remediation attempt",
        {
          ...persistedExecution,
          remediation_attempt_id: "00000000-0000-4000-8000-000000000001",
        },
      ],
      [
        "inconsistent execution lifecycle",
        {
          ...persistedExecution,
          status: "pending",
        },
      ],
    ] as const)(
      "rejects invalid execution submission recovery records: %s",
      async (_scenario, execution) => {
        createRemediationExecutionMock.mockRejectedValue(
          new ApiError("network_error"),
        );

        const user = await confirmExecution();

        await user.click(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        );

        await screen.findByText(uncertainMessage);

        getRemediationExecutionForAttemptMock.mockResolvedValue(execution);

        await user.click(
          screen.getByRole("button", {
            name: "Refresh execution record",
          }),
        );

        expect(
          await screen.findByText(
            "Unable to retrieve the persisted execution.",
          ),
        ).toBeInTheDocument();

        expect(
          screen.queryByText(
            "A persisted execution was retrieved. The original submission outcome remains unconfirmed.",
          ),
        ).not.toBeInTheDocument();

        expect(
          screen.queryByRole("button", {
            name: executionButtonName,
          }),
        ).not.toBeInTheDocument();

        expect(createRemediationExecutionMock).toHaveBeenCalledTimes(1);
      },
    );

    it("requires fresh execution confirmation after the reviewed fingerprint changes", async () => {
      const user = await confirmExecution();

      expect(
        screen.getByRole("button", {
          name: executionButtonName,
        }),
      ).toBeEnabled();

      getRemediationReviewMock.mockResolvedValue({
        ...authorizedReview,
        review_fingerprint: previousReviewFingerprint,
        approval: {
          ...approval,
          review_fingerprint: previousReviewFingerprint,
        },
      });

      await user.click(
        screen.getByRole("button", {
          name: "Refresh review",
        }),
      );

      await waitFor(() => {
        expect(
          screen.getByRole("checkbox", {
            name: confirmationLabel,
          }),
        ).not.toBeChecked();

        expect(
          screen.getByRole("button", {
            name: executionButtonName,
          }),
        ).toBeDisabled();
      });

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });
  });
});

describe("Execution results workspace", () => {
  const executionId = "9c83da31-5f1c-4c12-a2c8-712ae2983bcd";

  const executionPath = `/executions/${executionId}`;

  const createdAt = "2026-12-10T08:00:00Z";
  const startedAt = "2026-12-10T08:00:01Z";
  const acknowledgedAt = "2026-12-10T08:00:04Z";
  const finishedAt = "2026-12-10T08:01:34Z";

  const pendingExecution: RemediationExecution = {
    id: executionId,
    remediation_attempt_id: attemptId,
    approval_id: approvalId,
    operator_id: "local-operator",
    status: "pending",
    plan_snapshot: planned.plan,
    changes_state: true,
    requires_approval: true,
    action_results: [],
    verification_result: null,
    error_code: null,
    created_at: createdAt,
    started_at: null,
    acknowledgement_received_at: null,
    finished_at: null,
  };

  const runningExecution: RemediationExecution = {
    ...pendingExecution,
    status: "running",
    started_at: startedAt,
  };

  const blockedExecution: RemediationExecution = {
    ...pendingExecution,
    status: "blocked",
    error_code: "execution_blocked",
    finished_at: finishedAt,
  };

  const failedExecution: RemediationExecution = {
    ...runningExecution,
    status: "failed",
    error_code: "execution_failed",
    finished_at: finishedAt,
  };

  const indeterminateExecution: RemediationExecution = {
    ...runningExecution,
    status: "indeterminate",
    error_code: "execution_indeterminate",
    finished_at: finishedAt,
  };

  const recoveringExecution: RemediationExecution = {
    ...runningExecution,
    status: "pending_recovery",
    acknowledgement_received_at: acknowledgedAt,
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
      {
        action: "inspect_service_metrics",
        status: "succeeded",
        details: {
          service_name: "demo-api",
          error_rate_percent: 100,
        },
      },
      {
        action: "reset_demo_fault",
        status: "succeeded",
        details: {
          service_name: "demo-api",
        },
      },
    ],
  };

  const succeededExecution: RemediationExecution = {
    ...recoveringExecution,
    status: "succeeded",
    finished_at: finishedAt,
    verification_result: {
      status: "verified",
      evidence: {
        health_endpoint_ok: true,
        availability: 1,
        request_rate: 12,
        error_rate_percent: 0,
        p95_latency_seconds: 0.042,
      },
    },
  };

  it("protects execution results while disconnected", () => {
    renderResult(executionPath);

    expect(
      screen.getByRole("heading", {
        name: "Remediation execution",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(getRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it("rejects invalid execution identifiers before retrieval", async () => {
    renderResult("/executions/invalid-identifier");

    await connectOperator();

    expect(
      await screen.findByText("Invalid execution identifier."),
    ).toBeInTheDocument();

    expect(getRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it.each([
    [pendingExecution, "Pending"],
    [runningExecution, "Running"],
    [blockedExecution, "Blocked"],
    [failedExecution, "Failed"],
    [indeterminateExecution, "Indeterminate"],
    [recoveringExecution, "Pending recovery"],
    [succeededExecution, "Succeeded"],
  ] as const)(
    "presents persisted execution status: %s",
    async (execution, label) => {
      getRemediationExecutionMock.mockResolvedValue(execution);

      renderResult(executionPath);

      await connectOperator();

      const region = await screen.findByRole("region", {
        name: "Execution status",
      });

      expect(within(region).getByText(label)).toBeInTheDocument();

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);

      expect(getRemediationExecutionMock).toHaveBeenCalledWith(
        validToken,
        executionId,
        expect.any(AbortSignal),
      );

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();

      expect(
        screen.queryByRole("button", {
          name: "Execute remediation",
        }),
      ).not.toBeInTheDocument();
    },
  );

  it("presents persisted execution metadata and lifecycle timestamps", async () => {
    getRemediationExecutionMock.mockResolvedValue(succeededExecution);

    renderResult(executionPath);

    await connectOperator();

    const metadata = await screen.findByRole("region", {
      name: "Execution metadata",
    });

    expect(metadata).toHaveTextContent(executionId);
    expect(metadata).toHaveTextContent(attemptId);
    expect(metadata).toHaveTextContent(approvalId);
    expect(metadata).toHaveTextContent("local-operator");

    const timeline = screen.getByRole("region", {
      name: "Execution timeline",
    });

    expect(timeline).toHaveTextContent("2026-12-10 08:00:00 UTC");

    expect(timeline).toHaveTextContent("2026-12-10 08:00:01 UTC");

    expect(timeline).toHaveTextContent("2026-12-10 08:00:04 UTC");

    expect(timeline).toHaveTextContent("2026-12-10 08:01:34 UTC");
  });

  it("preserves planned action ordering and individual execution results", async () => {
    getRemediationExecutionMock.mockResolvedValue(recoveringExecution);

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Ordered action results",
    });

    const actions = within(region).getAllByRole("article");

    expect(actions).toHaveLength(3);

    expect(actions[0]).toHaveTextContent("Check service health");

    expect(actions[1]).toHaveTextContent("Inspect service metrics");

    expect(actions[2]).toHaveTextContent("Reset demo fault");

    for (const action of actions) {
      expect(action).toHaveTextContent("Succeeded");
      expect(action).toHaveTextContent("demo-api");
    }

    expect(actions[0]).toHaveTextContent("http_status");
    expect(actions[0]).toHaveTextContent("200");

    expect(actions[1]).toHaveTextContent("error_rate_percent");

    expect(actions[1]).toHaveTextContent("100");
  });

  it("does not claim that unexecuted actions have succeeded", async () => {
    getRemediationExecutionMock.mockResolvedValue(pendingExecution);

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Ordered action results",
    });

    const actions = within(region).getAllByRole("article");

    expect(actions).toHaveLength(3);

    for (const action of actions) {
      expect(action).toHaveTextContent("Not executed");

      expect(action).not.toHaveTextContent("Succeeded");
    }
  });

  it("distinguishes reset acknowledgement from verified recovery", async () => {
    getRemediationExecutionMock.mockResolvedValue(recoveringExecution);

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Recovery verification",
    });

    expect(region).toHaveTextContent("Reset acknowledged.");

    expect(region).toHaveTextContent(
      "Independent recovery verification is pending.",
    );

    expect(region).not.toHaveTextContent("Recovery verified.");
  });

  it("presents persisted independent recovery evidence", async () => {
    getRemediationExecutionMock.mockResolvedValue(succeededExecution);

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Recovery verification",
    });

    expect(region).toHaveTextContent("Recovery verified.");

    expect(region).toHaveTextContent("health_endpoint_ok");
    expect(region).toHaveTextContent("availability");
    expect(region).toHaveTextContent("request_rate");
    expect(region).toHaveTextContent("error_rate_percent");
    expect(region).toHaveTextContent("p95_latency_seconds");
    expect(region).toHaveTextContent("0.042");
  });

  it("displays a loading state without inventing execution results", async () => {
    getRemediationExecutionMock.mockImplementation(
      () => new Promise<RemediationExecution>(() => {}),
    );

    renderResult(executionPath);

    await connectOperator();

    expect(
      await screen.findByText("Loading execution results..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Ordered action results",
      }),
    ).not.toBeInTheDocument();
  });

  it("displays a not-found state for a missing execution", async () => {
    getRemediationExecutionMock.mockRejectedValue(
      new ApiError("http_error", 404),
    );

    renderResult(executionPath);

    await connectOperator();

    expect(await screen.findByText("Execution not found.")).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Ordered action results",
      }),
    ).not.toBeInTheDocument();
  });

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal execution failure"),
  ])(
    "sanitizes execution retrieval failures and permits read-only retries: %s",
    async (error) => {
      getRemediationExecutionMock
        .mockRejectedValueOnce(error)
        .mockResolvedValueOnce(pendingExecution);

      renderResult(executionPath);

      const user = await connectOperator();

      expect(
        await screen.findByText("Unable to load execution results."),
      ).toBeInTheDocument();

      expect(
        screen.queryByText("Sensitive internal execution failure"),
      ).not.toBeInTheDocument();

      await user.click(
        screen.getByRole("button", {
          name: "Retry",
        }),
      );

      const region = await screen.findByRole("region", {
        name: "Execution status",
      });

      expect(region).toHaveTextContent("Pending");

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(2);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    },
  );

  it("refreshes persisted execution status without submitting another execution", async () => {
    getRemediationExecutionMock
      .mockResolvedValueOnce(pendingExecution)
      .mockResolvedValueOnce(runningExecution);

    renderResult(executionPath);

    const user = await connectOperator();

    const initialStatus = await screen.findByRole("region", {
      name: "Execution status",
    });

    expect(initialStatus).toHaveTextContent("Pending");

    await user.click(
      screen.getByRole("button", {
        name: "Refresh execution",
      }),
    );

    await waitFor(() => {
      expect(
        screen.getByRole("region", {
          name: "Execution status",
        }),
      ).toHaveTextContent("Running");
    });

    expect(getRemediationExecutionMock).toHaveBeenCalledTimes(2);

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it("invalidates the operator session after unauthorized execution retrieval", async () => {
    getRemediationExecutionMock.mockRejectedValue(
      new ApiError("http_error", 401),
    );

    renderResult(executionPath);

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();
  });

  it("cancels execution retrieval on disconnection", async () => {
    let resolveExecution!: (execution: RemediationExecution) => void;

    const pendingRequest = new Promise<RemediationExecution>((resolve) => {
      resolveExecution = resolve;
    });

    getRemediationExecutionMock.mockReturnValue(pendingRequest);

    renderResult(executionPath);

    const user = await connectOperator();

    await screen.findByText("Loading execution results...");

    const signal = getRemediationExecutionMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveExecution(succeededExecution);
      await pendingRequest;
    });

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();

    expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();
  });

  it("fails closed when a persisted execution has a mismatched identifier", async () => {
    getRemediationExecutionMock.mockResolvedValue({
      ...pendingExecution,
      id: "00000000-0000-4000-8000-000000000001",
    });

    renderResult(executionPath);

    await connectOperator();

    expect(
      await screen.findByText("Unable to load execution results."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();
  });

  describe("Recovery management", () => {
    const historyRegion = "Recovery attempt history";

    const reconcileButton = "Reconcile recovery";

    async function openRecoveryWorkspace(
      execution: RemediationExecution = recoveringExecution,
    ) {
      getRemediationExecutionMock.mockResolvedValue(execution);

      renderResult(executionPath);

      return await connectOperator();
    }

    it("does not retrieve recovery history without authentication", () => {
      renderResult(executionPath);

      expect(getRemediationRecoveryAttemptsMock).not.toHaveBeenCalled();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("retrieves persisted recovery history without automatically initiating reconciliation", async () => {
      await openRecoveryWorkspace();

      const region = await screen.findByRole("region", {
        name: historyRegion,
      });

      expect(
        await within(region).findByText("No recovery attempts recorded."),
      ).toBeInTheDocument();

      expect(getRemediationRecoveryAttemptsMock).toHaveBeenCalledWith(
        validToken,
        executionId,
        expect.any(AbortSignal),
      );

      expect(getRemediationRecoveryAttemptsMock).toHaveBeenCalledTimes(1);

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("presents ordered recovery attempts with persisted outcomes and timestamps", async () => {
      getRemediationRecoveryAttemptsMock.mockResolvedValue([
        firstRecoveryAttempt,
        secondRecoveryAttempt,
      ]);

      await openRecoveryWorkspace(succeededExecution);

      const region = await screen.findByRole("region", {
        name: historyRegion,
      });

      const attempts = await within(region).findAllByRole("article");

      expect(attempts).toHaveLength(2);

      expect(attempts[0]).toHaveTextContent("Attempt #1");

      expect(attempts[0]).toHaveTextContent("Retry");

      expect(attempts[0]).toHaveTextContent("recovery_not_verified");

      expect(attempts[0]).toHaveTextContent("2026-12-10 08:00:34 UTC");

      expect(attempts[0]).toHaveTextContent("2026-12-10 08:01:34 UTC");

      expect(attempts[0]).toHaveTextContent("2026-12-10 08:00:40 UTC");

      expect(attempts[1]).toHaveTextContent("Attempt #2");

      expect(attempts[1]).toHaveTextContent("Succeeded");

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("prevents reconciliation while recovery history is loading", async () => {
      getRemediationRecoveryAttemptsMock.mockImplementation(
        () => new Promise<RecoveryAttempts>(() => {}),
      );

      await openRecoveryWorkspace();

      expect(
        await screen.findByText("Loading recovery attempts..."),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("button", {
          name: reconcileButton,
        }),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("fails closed after recovery history retrieval fails and allows a read-only retry", async () => {
      getRemediationRecoveryAttemptsMock
        .mockRejectedValueOnce(
          new Error("Sensitive recovery retrieval failure"),
        )
        .mockResolvedValueOnce([]);

      const user = await openRecoveryWorkspace();

      expect(
        await screen.findByText("Unable to load recovery attempts."),
      ).toBeInTheDocument();

      expect(
        screen.queryByText("Sensitive recovery retrieval failure"),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("button", {
          name: reconcileButton,
        }),
      ).not.toBeInTheDocument();

      await user.click(
        screen.getByRole("button", {
          name: "Refresh recovery history",
        }),
      );

      expect(
        await screen.findByText("No recovery attempts recorded."),
      ).toBeInTheDocument();

      expect(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      ).toBeEnabled();

      expect(getRemediationRecoveryAttemptsMock).toHaveBeenCalledTimes(2);

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("rejects recovery records belonging to another execution", async () => {
      getRemediationRecoveryAttemptsMock.mockResolvedValue([
        {
          ...firstRecoveryAttempt,
          execution_id: "00000000-0000-4000-8000-000000000001",
        },
      ]);

      await openRecoveryWorkspace();

      expect(
        await screen.findByText("Unable to load recovery attempts."),
      ).toBeInTheDocument();

      expect(
        screen.queryByRole("button", {
          name: reconcileButton,
        }),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it.each([
      pendingExecution,
      runningExecution,
      blockedExecution,
      failedExecution,
      indeterminateExecution,
      succeededExecution,
    ])(
      "does not permit reconciliation for execution status $status",
      async (execution) => {
        await openRecoveryWorkspace(execution);

        await screen.findByText("No recovery attempts recorded.");

        expect(
          screen.queryByRole("button", {
            name: reconcileButton,
          }),
        ).not.toBeInTheDocument();

        expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
      },
    );

    it("requires explicit operator interaction to initiate reconciliation", async () => {
      reconcileRemediationRecoveryMock.mockResolvedValue({
        execution_id: executionId,
        result: "waiting_for_window",
      });

      const user = await openRecoveryWorkspace();

      const button = await screen.findByRole("button", {
        name: reconcileButton,
      });

      expect(button).toBeEnabled();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();

      await user.click(button);

      await waitFor(() => {
        expect(reconcileRemediationRecoveryMock).toHaveBeenCalledWith(
          validToken,
          executionId,
          expect.any(AbortSignal),
        );
      });

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("prevents synchronous duplicate reconciliation requests", async () => {
      reconcileRemediationRecoveryMock.mockImplementation(
        () => new Promise<never>(() => {}),
      );

      await openRecoveryWorkspace();

      const button = await screen.findByRole("button", {
        name: reconcileButton,
      });

      await act(async () => {
        button.click();
        button.click();
      });

      expect(
        await screen.findByText("Reconciling recovery..."),
      ).toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("independently retrieves persisted execution and recovery records after reconciliation", async () => {
      let resolveVerification!: (execution: RemediationExecution) => void;

      const pendingVerification = new Promise<RemediationExecution>(
        (resolve) => {
          resolveVerification = resolve;
        },
      );

      getRemediationExecutionMock
        .mockResolvedValueOnce(recoveringExecution)
        .mockReturnValueOnce(pendingVerification);

      getRemediationRecoveryAttemptsMock
        .mockResolvedValueOnce([])
        .mockResolvedValue([firstRecoveryAttempt, secondRecoveryAttempt]);

      reconcileRemediationRecoveryMock.mockResolvedValue({
        execution_id: executionId,
        result: "succeeded",
      });

      renderResult(executionPath);

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      await waitFor(() => {
        expect(getRemediationExecutionMock).toHaveBeenCalledTimes(2);
      });

      expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();

      await act(async () => {
        resolveVerification(succeededExecution);
      });

      expect(await screen.findByText("Recovery verified.")).toBeInTheDocument();

      const region = await screen.findByRole("region", {
        name: historyRegion,
      });

      await waitFor(() => {
        expect(region).toHaveTextContent("Attempt #2");

        expect(region).toHaveTextContent("Succeeded");
      });

      expect(
        getRemediationRecoveryAttemptsMock.mock.calls.length,
      ).toBeGreaterThanOrEqual(2);

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(
        screen.queryByRole("button", {
          name: reconcileButton,
        }),
      ).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("does not automatically repeat an uncertain reconciliation request", async () => {
      reconcileRemediationRecoveryMock.mockRejectedValue(
        new ApiError("network_error"),
      );

      const user = await openRecoveryWorkspace();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      expect(
        await screen.findByText("Unable to confirm recovery reconciliation."),
      ).toBeInTheDocument();

      expect(
        screen.getByRole("button", {
          name: reconcileButton,
        }),
      ).toBeDisabled();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();

      expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();
    });

    it("invalidates the operator session after unauthorized recovery history retrieval", async () => {
      getRemediationRecoveryAttemptsMock.mockRejectedValue(
        new ApiError("http_error", 401),
      );

      getRemediationExecutionMock.mockResolvedValue(recoveringExecution);

      renderResult(executionPath);

      const user = userEvent.setup();

      await user.type(screen.getByLabelText("Operator token"), validToken);

      await user.click(
        screen.getByRole("button", {
          name: "Connect",
        }),
      );

      await waitFor(() => {
        expect(getRemediationRecoveryAttemptsMock).toHaveBeenCalledTimes(1);
      });

      expect(await screen.findByText("Not connected")).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: historyRegion,
        }),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it("presents an active recovery lease without inventing a completion timestamp", async () => {
      getRemediationRecoveryAttemptsMock.mockResolvedValue([
        {
          ...firstRecoveryAttempt,
          status: "running",
          finished_at: null,
          error_code: null,
        },
      ]);

      await openRecoveryWorkspace();

      const region = await screen.findByRole("region", {
        name: historyRegion,
      });

      const attempt = await within(region).findByRole("article");

      expect(attempt).toHaveTextContent("Attempt #1");
      expect(attempt).toHaveTextContent("Running");
      expect(attempt).toHaveTextContent("Not recorded");

      expect(attempt).toHaveTextContent("2026-12-10 08:01:34 UTC");

      expect(attempt).not.toHaveTextContent("Error code:");

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });

    it.each(["succeeded", "indeterminate", "manual_review"] as const)(
      "blocks reconciliation when persisted history contains a terminal attempt: %s",
      async (status) => {
        getRemediationRecoveryAttemptsMock.mockResolvedValue([
          {
            ...firstRecoveryAttempt,
            status,
            error_code: status === "succeeded" ? null : "recovery_not_verified",
          },
        ]);

        await openRecoveryWorkspace();

        expect(
          await screen.findByText(/A terminal recovery attempt is recorded/),
        ).toBeInTheDocument();

        expect(
          screen.queryByRole("button", {
            name: reconcileButton,
          }),
        ).not.toBeInTheDocument();

        expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();

        expect(
          screen.queryByText("Recovery verified."),
        ).not.toBeInTheDocument();
      },
    );

    it.each([
      {
        scenario: "mismatched execution identifier",
        response: {
          execution_id: "00000000-0000-4000-8000-000000000001",
          result: "succeeded",
        },
      },
      {
        scenario: "unsupported reconciliation result",
        response: {
          execution_id: executionId,
          result: "unsupported_result",
        },
      },
    ])(
      "fails closed after an invalid reconciliation acknowledgement: $scenario",
      async ({ response }) => {
        reconcileRemediationRecoveryMock.mockResolvedValue(
          response as Awaited<ReturnType<typeof reconcileRemediationRecovery>>,
        );

        const user = await openRecoveryWorkspace();

        await user.click(
          await screen.findByRole("button", {
            name: reconcileButton,
          }),
        );

        expect(
          await screen.findByText("Unable to confirm recovery reconciliation."),
        ).toBeInTheDocument();

        expect(
          screen.getByRole("button", {
            name: reconcileButton,
          }),
        ).toBeDisabled();

        expect(
          screen.queryByText("Recovery verified."),
        ).not.toBeInTheDocument();

        expect(getRemediationExecutionMock).toHaveBeenCalledTimes(1);

        expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

        expect(createRemediationExecutionMock).not.toHaveBeenCalled();
      },
    );

    it("invalidates the operator session after unauthorized reconciliation", async () => {
      reconcileRemediationRecoveryMock.mockRejectedValue(
        new ApiError("http_error", 401),
      );

      const user = await openRecoveryWorkspace();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      expect(await screen.findByText("Not connected")).toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: historyRegion,
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByRole("region", {
          name: "Execution metadata",
        }),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("cancels reconciliation and isolates its late response from a newly connected session", async () => {
      let resolveReconciliation!: (
        response: Awaited<ReturnType<typeof reconcileRemediationRecovery>>,
      ) => void;

      reconcileRemediationRecoveryMock.mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveReconciliation = resolve;
          }),
      );

      const user = await openRecoveryWorkspace();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      await screen.findByText("Reconciling recovery...");

      const signal = reconcileRemediationRecoveryMock.mock.calls[0][2];

      await user.click(
        screen.getByRole("button", {
          name: "Disconnect",
        }),
      );

      expect(signal?.aborted).toBe(true);

      expect(
        screen.queryByRole("region", {
          name: historyRegion,
        }),
      ).not.toBeInTheDocument();

      await connectOperator();

      expect(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      ).toBeEnabled();

      await act(async () => {
        resolveReconciliation({
          execution_id: executionId,
          result: "succeeded",
        });
      });

      expect(
        screen.getByRole("button", {
          name: reconcileButton,
        }),
      ).toBeEnabled();

      expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();

      expect(
        screen.queryByText("Last reconciliation response"),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(2);

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("preserves uncertain reconciliation protection across workspace navigation", async () => {
      let resolveReconciliation!: (
        response: Awaited<ReturnType<typeof reconcileRemediationRecovery>>,
      ) => void;

      reconcileRemediationRecoveryMock.mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveReconciliation = resolve;
          }),
      );

      getRemediationReviewMock.mockResolvedValue({
        ...review,
        investigation: {
          ...investigation,
          incident_context: {
            ...investigation.incident_context,
            fault_state: {
              instance_id: "ac83da31-5f1c-4c12-a2c8-712ae2983bcd",
              generation: 3,
              mode: "error_rate",
              changed_at: "2026-12-09T04:50:00Z",
            },
          },
        },
        approval,
        approval_matches_current_review: true,
      });

      getRemediationExecutionForAttemptMock.mockResolvedValue(
        recoveringExecution,
      );

      const user = await openRecoveryWorkspace();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      await screen.findByText("Reconciling recovery...");

      const signal = reconcileRemediationRecoveryMock.mock.calls[0][2];

      await user.click(
        screen.getByRole("link", {
          name: "Back to remediation attempt",
        }),
      );

      expect(signal?.aborted).toBe(true);

      await act(async () => {
        resolveReconciliation({
          execution_id: executionId,
          result: "succeeded",
        });
      });

      await user.click(
        await screen.findByRole("link", {
          name: "Review remediation proposal",
        }),
      );

      await user.click(
        await screen.findByRole("link", {
          name: "View execution results",
        }),
      );

      expect(
        await screen.findByText("Unable to confirm recovery reconciliation."),
      ).toBeInTheDocument();

      expect(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      ).toBeDisabled();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("permits another explicit reconciliation after a confirmed nonterminal response and fresh retrieval", async () => {
      reconcileRemediationRecoveryMock
        .mockResolvedValueOnce({
          execution_id: executionId,
          result: "waiting_for_window",
        })
        .mockResolvedValueOnce({
          execution_id: executionId,
          result: "waiting_for_retry",
        });

      const user = await openRecoveryWorkspace();

      await user.click(
        await screen.findByRole("button", {
          name: reconcileButton,
        }),
      );

      expect(
        await screen.findByText("Waiting for verification window"),
      ).toBeInTheDocument();

      await waitFor(() => {
        expect(
          screen.getByRole("button", {
            name: reconcileButton,
          }),
        ).toBeEnabled();
      });

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(2);

      expect(
        getRemediationRecoveryAttemptsMock.mock.calls.length,
      ).toBeGreaterThanOrEqual(2);

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(1);

      await user.click(
        screen.getByRole("button", {
          name: reconcileButton,
        }),
      );

      expect(
        await screen.findByText("Waiting for retry interval"),
      ).toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).toHaveBeenCalledTimes(2);

      expect(getRemediationExecutionMock).toHaveBeenCalledTimes(3);

      expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();

      expect(createRemediationExecutionMock).not.toHaveBeenCalled();
    });

    it("cancels pending recovery history retrieval on disconnection", async () => {
      let resolveHistory!: (attempts: RecoveryAttempts) => void;

      getRemediationRecoveryAttemptsMock.mockImplementation(
        () =>
          new Promise<RecoveryAttempts>((resolve) => {
            resolveHistory = resolve;
          }),
      );

      const user = await openRecoveryWorkspace();

      await screen.findByText("Loading recovery attempts...");

      const signal = getRemediationRecoveryAttemptsMock.mock.calls[0][2];

      await user.click(
        screen.getByRole("button", {
          name: "Disconnect",
        }),
      );

      expect(signal?.aborted).toBe(true);

      await act(async () => {
        resolveHistory([firstRecoveryAttempt]);
      });

      expect(
        screen.queryByRole("region", {
          name: historyRegion,
        }),
      ).not.toBeInTheDocument();

      expect(reconcileRemediationRecoveryMock).not.toHaveBeenCalled();
    });
  });

  it("opens an existing execution and returns to the originating remediation attempt", async () => {
    getRemediationReviewMock.mockResolvedValue({
      ...review,
      investigation: {
        ...investigation,
        incident_context: {
          ...investigation.incident_context,
          fault_state: {
            instance_id: "ac83da31-5f1c-4c12-a2c8-712ae2983bcd",
            generation: 3,
            mode: "error_rate",
            changed_at: "2026-12-09T04:50:00Z",
          },
        },
      },
      approval,
      approval_matches_current_review: true,
    });

    getRemediationExecutionForAttemptMock.mockResolvedValue(pendingExecution);

    getRemediationExecutionMock.mockResolvedValue(runningExecution);

    renderResult(`/remediation/${attemptId}/review`);

    const user = await connectOperator();

    const executionLink = await screen.findByRole("link", {
      name: "View execution results",
    });

    expect(executionLink).toHaveAttribute("href", executionPath);

    await user.click(executionLink);

    const region = await screen.findByRole("region", {
      name: "Execution status",
    });

    expect(region).toHaveTextContent("Running");

    const backLink = screen.getByRole("link", {
      name: "Back to remediation attempt",
    });

    expect(backLink).toHaveAttribute("href", `/remediation/${attemptId}`);

    await user.click(backLink);

    expect(
      await screen.findByRole("heading", {
        name: "Remediation attempt",
      }),
    ).toBeInTheDocument();

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it("presents diagnostic-only executions without claiming state-changing recovery", async () => {
    const diagnosticExecution: RemediationExecution = {
      ...succeededExecution,
      approval_id: null,
      changes_state: false,
      requires_approval: false,
      acknowledgement_received_at: null,
      verification_result: null,
      plan_snapshot: {
        ...planned.plan,
        actions: planned.plan.actions.slice(0, 2),
        limitations: [],
      },
      action_results: succeededExecution.action_results.slice(0, 2),
    };

    getRemediationExecutionMock.mockResolvedValue(diagnosticExecution);

    renderResult(executionPath);

    await connectOperator();

    const stateChange = await screen.findByRole("region", {
      name: "State change",
    });

    expect(stateChange).toHaveTextContent("No");

    expect(
      screen.getByRole("region", {
        name: "Approval requirement",
      }),
    ).toHaveTextContent("Not required");

    expect(
      screen.getByRole("region", {
        name: "Execution metadata",
      }),
    ).toHaveTextContent("Not required");

    expect(
      screen.getByRole("region", {
        name: "Executed plan snapshot",
      }),
    ).toHaveTextContent("No limitations reported.");

    const recovery = screen.getByRole("region", {
      name: "Recovery verification",
    });

    expect(recovery).toHaveTextContent(
      "State-changing recovery verification is not required for this diagnostic-only execution.",
    );

    expect(recovery).not.toHaveTextContent("Recovery verified.");

    expect(screen.queryByText("Reset demo fault")).not.toBeInTheDocument();
  });

  it("preserves failed action results and does not claim subsequent actions succeeded", async () => {
    const partialExecution: RemediationExecution = {
      ...failedExecution,
      error_code: "metrics_unavailable",
      action_results: [
        recoveringExecution.action_results[0],
        {
          action: "inspect_service_metrics",
          status: "failed",
          details: {
            service_name: "demo-api",
          },
          error_code: "metrics_unavailable",
        },
      ],
    };

    getRemediationExecutionMock.mockResolvedValue(partialExecution);

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Ordered action results",
    });

    const actions = within(region).getAllByRole("article");

    expect(actions).toHaveLength(3);

    expect(actions[0]).toHaveTextContent("Succeeded");

    expect(actions[1]).toHaveTextContent("Failed");

    expect(actions[1]).toHaveTextContent("metrics_unavailable");

    expect(actions[2]).toHaveTextContent("Not executed");

    expect(
      screen.getByRole("region", {
        name: "Actions succeeded",
      }),
    ).toHaveTextContent("1 / 3");

    expect(
      screen.getByRole("region", {
        name: "Execution error",
      }),
    ).toHaveTextContent("metrics_unavailable");

    expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();
  });

  it("does not interpret an acknowledged indeterminate execution as verified recovery", async () => {
    getRemediationExecutionMock.mockResolvedValue({
      ...recoveringExecution,
      status: "indeterminate",
      error_code: "recovery_indeterminate",
      finished_at: finishedAt,
      verification_result: {
        status: "indeterminate",
        evidence: {
          health_endpoint_ok: false,
        },
      },
    });

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Recovery verification",
    });

    expect(region).toHaveTextContent("Reset acknowledged.");

    expect(region).toHaveTextContent(
      "Independent recovery has not been verified.",
    );

    expect(region).toHaveTextContent("health_endpoint_ok");

    expect(region).not.toHaveTextContent("Recovery verified.");

    expect(
      screen.getByRole("region", {
        name: "Execution status",
      }),
    ).toHaveTextContent("Indeterminate");
  });

  it("rejects execution records with inconsistent lifecycle timestamps", async () => {
    getRemediationExecutionMock.mockResolvedValue({
      ...pendingExecution,
      finished_at: finishedAt,
    });

    renderResult(executionPath);

    await connectOperator();

    expect(
      await screen.findByText("Unable to load execution results."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Ordered action results",
      }),
    ).not.toBeInTheDocument();
  });

  it("accepts equivalent execution UUID casing", async () => {
    getRemediationExecutionMock.mockResolvedValue({
      ...pendingExecution,
      id: executionId.toUpperCase(),
    });

    renderResult(executionPath);

    await connectOperator();

    const region = await screen.findByRole("region", {
      name: "Execution metadata",
    });

    expect(region).toHaveTextContent(executionId.toUpperCase());

    expect(
      screen.getByRole("region", {
        name: "Execution status",
      }),
    ).toHaveTextContent("Pending");
  });

  it("removes stale execution results during refresh and after a retrieval failure", async () => {
    let rejectRefresh!: (error: unknown) => void;

    const pendingRefresh = new Promise<RemediationExecution>((_, reject) => {
      rejectRefresh = reject;
    });

    getRemediationExecutionMock
      .mockResolvedValueOnce(succeededExecution)
      .mockReturnValueOnce(pendingRefresh);

    renderResult(executionPath);

    const user = await connectOperator();

    expect(await screen.findByText("Recovery verified.")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Refresh execution",
      }),
    );

    expect(
      await screen.findByText("Loading execution results..."),
    ).toBeInTheDocument();

    expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();

    await act(async () => {
      rejectRefresh(new ApiError("http_error", 503));
    });

    expect(
      await screen.findByText("Unable to load execution results."),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();

    getRemediationExecutionMock.mockResolvedValueOnce(succeededExecution);

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    expect(await screen.findByText("Recovery verified.")).toBeInTheDocument();

    expect(getRemediationExecutionMock).toHaveBeenCalledTimes(3);

    expect(createRemediationExecutionMock).not.toHaveBeenCalled();
  });

  it("removes previously retrieved execution evidence after operator disconnection", async () => {
    getRemediationExecutionMock.mockResolvedValue(succeededExecution);

    renderResult(executionPath);

    const user = await connectOperator();

    expect(await screen.findByText("Recovery verified.")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Execution metadata",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Ordered action results",
      }),
    ).not.toBeInTheDocument();

    expect(screen.queryByText("Recovery verified.")).not.toBeInTheDocument();
  });

  type RecoveryAttempts = Awaited<
    ReturnType<typeof getRemediationRecoveryAttempts>
  >;

  const firstRecoveryAttempt: RecoveryAttempts[number] = {
    execution_id: executionId,
    attempt_number: 1,
    status: "retry",
    started_at: "2026-12-10T08:00:34Z",
    lease_expires_at: "2026-12-10T08:01:34Z",
    finished_at: "2026-12-10T08:00:40Z",
    error_code: "recovery_not_verified",
  };

  const secondRecoveryAttempt: RecoveryAttempts[number] = {
    execution_id: executionId,
    attempt_number: 2,
    status: "succeeded",
    started_at: "2026-12-10T08:01:10Z",
    lease_expires_at: "2026-12-10T08:02:10Z",
    finished_at: finishedAt,
    error_code: null,
  };
});
