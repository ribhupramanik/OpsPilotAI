import { z } from "zod";
import { ApiError, apiRequest } from "./client";
import {
  healthSchema,
  readinessSchema,
  incidentSchema,
  incidentListSchema,
  incidentFiltersSchema,
  dashboardSummarySchema,
  investigationCreatedSchema,
  investigationSchema,
  type HealthResponse,
  type ReadinessResponse,
  type Incident,
  type IncidentFilters,
  type IncidentListResponse,
  type DashboardSummaryResponse,
  type Investigation,
  type InvestigationCreatedResponse,
  investigationListFiltersSchema,
  investigationListResponseSchema,
  type InvestigationListFilters,
  type InvestigationListResponse,
  remediationCreatedSchema,
  remediationAttemptSchema,
  type RemediationCreatedResponse,
  type RemediationAttempt,
  remediationListFiltersSchema,
  remediationListResponseSchema,
  type RemediationListFilters,
  type RemediationListResponse,
  approvalRequestSchema,
  approvalCreatedSchema,
  remediationReviewSchema,
  type ApprovalRequest,
  type ApprovalCreatedResponse,
  type RemediationReview,
  executionRequestSchema,
  executionCreatedSchema,
  type ExecutionRequest,
  type ExecutionCreatedResponse,
  executionSchema,
  type RemediationExecution,
  recoveryHistorySchema,
  recoveryReconciliationSchema,
  type RecoveryHistory,
  type RecoveryReconciliationResponse,
} from "./schemas";

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest("/health", healthSchema, {
    signal,
  });
}

export async function getReadiness(
  signal?: AbortSignal,
): Promise<ReadinessResponse> {
  return apiRequest("/ready", readinessSchema, {
    signal,
  });
}

export async function listIncidents(
  token: string,
  filters: IncidentFilters = {},
  signal?: AbortSignal,
): Promise<IncidentListResponse> {
  const result = incidentFiltersSchema.safeParse(filters);

  if (!result.success) {
    throw new ApiError("invalid_request");
  }

  const { status, limit, offset } = result.data;

  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  if (status !== undefined) {
    params.set("status", status);
  }

  return apiRequest(`/incidents?${params.toString()}`, incidentListSchema, {
    token,
    signal,
  });
}

export async function getIncident(
  token: string,
  incidentId: string,
  signal?: AbortSignal,
): Promise<Incident> {
  const result = z.uuid().safeParse(incidentId);

  if (!result.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(`/incidents/${result.data}`, incidentSchema, {
    token,
    signal,
  });
}

export async function getDashboardSummary(
  token: string,
  signal?: AbortSignal,
): Promise<DashboardSummaryResponse> {
  return apiRequest("/dashboard/summary", dashboardSummarySchema, {
    token,
    signal,
  });
}

export async function createInvestigation(
  token: string,
  incidentId: string,
  signal?: AbortSignal,
): Promise<InvestigationCreatedResponse> {
  const identifier = z.uuid().safeParse(incidentId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/incidents/${identifier.data}/investigations`,
    investigationCreatedSchema,
    {
      method: "POST",
      token,
      signal,
    },
  );
}

export async function getInvestigation(
  token: string,
  investigationId: string,
  signal?: AbortSignal,
): Promise<Investigation> {
  const identifier = z.uuid().safeParse(investigationId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const investigation = await apiRequest(
    `/investigations/${identifier.data}`,
    investigationSchema,
    {
      token,
      signal,
    },
  );

  if (investigation.id.toLowerCase() !== identifier.data.toLowerCase()) {
    throw new ApiError("invalid_response");
  }

  return investigation;
}

export async function listInvestigations(
  token: string,
  filters: InvestigationListFilters = {},
  signal?: AbortSignal,
): Promise<InvestigationListResponse> {
  const parsed = investigationListFiltersSchema.safeParse(filters);

  if (!parsed.success) {
    throw new ApiError("invalid_request");
  }

  const { incident_id, status, limit, offset } = parsed.data;

  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  if (incident_id !== undefined) {
    params.set("incident_id", incident_id);
  }

  if (status !== undefined) {
    params.set("status", status);
  }

  const response = await apiRequest(
    `/investigations?${params.toString()}`,
    investigationListResponseSchema,
    {
      token,
      signal,
    },
  );

  if (
    response.limit !== limit ||
    response.offset !== offset ||
    response.items.length > limit
  ) {
    throw new ApiError("invalid_response");
  }

  const identifiers = new Set<string>();

  for (const investigation of response.items) {
    const identifier = investigation.id.toLowerCase();

    if (identifiers.has(identifier)) {
      throw new ApiError("invalid_response");
    }

    identifiers.add(identifier);

    if (
      incident_id !== undefined &&
      investigation.incident_id.toLowerCase() !== incident_id.toLowerCase()
    ) {
      throw new ApiError("invalid_response");
    }

    if (status !== undefined && investigation.status !== status) {
      throw new ApiError("invalid_response");
    }
  }

  return response;
}

export async function createRemediationAttempt(
  token: string,
  investigationId: string,
  signal?: AbortSignal,
): Promise<RemediationCreatedResponse> {
  const identifier = z.uuid().safeParse(investigationId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/investigations/${identifier.data}/remediation-attempts`,
    remediationCreatedSchema,
    {
      method: "POST",
      token,
      signal,
    },
  );
}

export async function getRemediationAttempt(
  token: string,
  attemptId: string,
  signal?: AbortSignal,
): Promise<RemediationAttempt> {
  const identifier = z.uuid().safeParse(attemptId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const attempt = await apiRequest(
    `/remediation-attempts/${identifier.data}`,
    remediationAttemptSchema,
    {
      token,
      signal,
    },
  );

  if (attempt.id.toLowerCase() !== identifier.data.toLowerCase()) {
    throw new ApiError("invalid_response");
  }

  return attempt;
}

export async function listRemediationAttempts(
  token: string,
  filters: RemediationListFilters = {},
  signal?: AbortSignal,
): Promise<RemediationListResponse> {
  const parsed = remediationListFiltersSchema.safeParse(filters);

  if (!parsed.success) {
    throw new ApiError("invalid_request");
  }

  const { investigation_id, status, limit, offset } = parsed.data;

  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  if (investigation_id !== undefined) {
    params.set("investigation_id", investigation_id);
  }

  if (status !== undefined) {
    params.set("status", status);
  }

  const response = await apiRequest(
    `/remediation-attempts?${params.toString()}`,
    remediationListResponseSchema,
    {
      token,
      signal,
    },
  );

  if (
    response.limit !== limit ||
    response.offset !== offset ||
    response.items.length > limit
  ) {
    throw new ApiError("invalid_response");
  }

  const identifiers = new Set<string>();

  for (const attempt of response.items) {
    const identifier = attempt.id.toLowerCase();

    if (identifiers.has(identifier)) {
      throw new ApiError("invalid_response");
    }

    identifiers.add(identifier);

    if (
      investigation_id !== undefined &&
      attempt.investigation_id.toLowerCase() !== investigation_id.toLowerCase()
    ) {
      throw new ApiError("invalid_response");
    }

    if (status !== undefined && attempt.status !== status) {
      throw new ApiError("invalid_response");
    }
  }

  return response;
}

export async function getRemediationReview(
  token: string,
  attemptId: string,
  signal?: AbortSignal,
): Promise<RemediationReview> {
  const identifier = z.uuid().safeParse(attemptId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const review = await apiRequest(
    `/remediation-attempts/${identifier.data}/review`,
    remediationReviewSchema,
    {
      token,
      signal,
    },
  );

  if (review.attempt.id.toLowerCase() !== identifier.data.toLowerCase()) {
    throw new ApiError("invalid_response");
  }

  return review;
}

export async function recordRemediationApproval(
  token: string,
  attemptId: string,
  request: ApprovalRequest,
  signal?: AbortSignal,
): Promise<ApprovalCreatedResponse> {
  const identifier = z.uuid().safeParse(attemptId);
  const parsed = approvalRequestSchema.safeParse(request);

  if (!identifier.success || !parsed.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/remediation-attempts/${identifier.data}/approval`,
    approvalCreatedSchema,
    {
      method: "POST",
      token,
      body: parsed.data,
      signal,
    },
  );
}

export async function createRemediationExecution(
  token: string,
  attemptId: string,
  request: ExecutionRequest,
  signal?: AbortSignal,
): Promise<ExecutionCreatedResponse> {
  const identifier = z.uuid().safeParse(attemptId);
  const parsed = executionRequestSchema.safeParse(request);

  if (!identifier.success || !parsed.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/remediation-attempts/${identifier.data}/executions`,
    executionCreatedSchema,
    {
      method: "POST",
      token,
      body: parsed.data,
      signal,
    },
  );
}

export async function getRemediationExecution(
  token: string,
  executionId: string,
  signal?: AbortSignal,
): Promise<RemediationExecution> {
  const identifier = z.uuid().safeParse(executionId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const execution = await apiRequest(
    `/executions/${identifier.data}`,
    executionSchema,
    {
      token,
      signal,
    },
  );

  if (execution.id.toLowerCase() !== identifier.data.toLowerCase()) {
    throw new ApiError("invalid_response");
  }

  return execution;
}

export async function getRemediationExecutionForAttempt(
  token: string,
  attemptId: string,
  signal?: AbortSignal,
): Promise<RemediationExecution> {
  const identifier = z.uuid().safeParse(attemptId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const execution = await apiRequest(
    `/remediation-attempts/${identifier.data}/execution`,
    executionSchema,
    {
      token,
      signal,
    },
  );

  if (
    execution.remediation_attempt_id.toLowerCase() !==
    identifier.data.toLowerCase()
  ) {
    throw new ApiError("invalid_response");
  }

  return execution;
}

export async function getRemediationRecoveryAttempts(
  token: string,
  executionId: string,
  signal?: AbortSignal,
): Promise<RecoveryHistory> {
  const identifier = z.uuid().safeParse(executionId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const attempts = await apiRequest(
    `/executions/${identifier.data}/recovery-attempts`,
    recoveryHistorySchema,
    {
      token,
      signal,
    },
  );

  if (
    attempts.some(
      (attempt) =>
        attempt.execution_id.toLowerCase() !== identifier.data.toLowerCase(),
    )
  ) {
    throw new ApiError("invalid_response");
  }

  return attempts;
}
export async function reconcileRemediationRecovery(
  token: string,
  executionId: string,
  signal?: AbortSignal,
): Promise<RecoveryReconciliationResponse> {
  const identifier = z.uuid().safeParse(executionId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const reconciliation = await apiRequest(
    `/executions/${identifier.data}/recovery/reconcile`,
    recoveryReconciliationSchema,
    {
      method: "POST",
      token,
      signal,
    },
  );

  if (
    reconciliation.execution_id.toLowerCase() !== identifier.data.toLowerCase()
  ) {
    throw new ApiError("invalid_response");
  }

  return reconciliation;
}
