import { z } from "zod";

export const healthSchema = z.object({
  status: z.literal("healthy"),
  service: z.literal("opspilot-api"),
});

export const readinessSchema = z.object({
  status: z.literal("ready"),
  service: z.literal("opspilot-api"),
  database: z.literal("available"),
  redis: z.literal("available").optional(),
});

export const incidentStatusSchema = z.enum([
  "open",
  "investigating",
  "resolved",
]);

const timestampSchema = z.iso.datetime({
  offset: true,
});

export const incidentSchema = z.object({
  id: z.uuid(),
  title: z.string(),
  description: z.string(),
  service_name: z.string(),
  severity: z.string(),
  status: incidentStatusSchema,
  incident_kind: z.string().nullable(),
  first_observed_at: timestampSchema.nullable(),
  last_observed_at: timestampSchema.nullable(),
  created_at: timestampSchema,
});

export const incidentListSchema = z.object({
  items: z.array(incidentSchema),
  limit: z.number().int().min(1).max(100),
  offset: z.number().int().nonnegative(),
});

export const incidentFiltersSchema = z.object({
  status: incidentStatusSchema.optional(),
  limit: z.number().int().min(1).max(100).default(20),
  offset: z.number().int().nonnegative().default(0),
});

export type HealthResponse = z.infer<typeof healthSchema>;

export type ReadinessResponse = z.infer<typeof readinessSchema>;

export type IncidentStatus = z.infer<typeof incidentStatusSchema>;

export type Incident = z.infer<typeof incidentSchema>;

export type IncidentListResponse = z.infer<typeof incidentListSchema>;

export type IncidentFilters = z.input<typeof incidentFiltersSchema>;

export const incidentActivityPointSchema = z.object({
  date: z.iso.date(),
  count: z.number().int().nonnegative(),
});

export const dashboardSummarySchema = z
  .object({
    active_incidents: z.number().int().nonnegative(),
    pending_approvals: z.number().int().nonnegative(),
    active_recoveries: z.number().int().nonnegative(),
    incident_activity: z.array(incidentActivityPointSchema).length(7),
    generated_at: z.iso.datetime(),
  })
  .refine(
    (summary) => {
      const snapshotDay = Date.parse(
        `${summary.generated_at.slice(0, 10)}T00:00:00Z`,
      );

      return summary.incident_activity.every((point, index) => {
        const expectedDay = snapshotDay - (6 - index) * 86400000;

        const actualDay = Date.parse(`${point.date}T00:00:00Z`);

        return actualDay === expectedDay;
      });
    },
    {
      message: "Invalid incident activity timeline",
      path: ["incident_activity"],
    },
  );

export type IncidentActivityPoint = z.infer<typeof incidentActivityPointSchema>;

export type DashboardSummaryResponse = z.infer<typeof dashboardSummarySchema>;

export const investigationStatusSchema = z.enum([
  "completed",
  "insufficient_evidence",
  "failed",
]);

export const investigationConfidenceSchema = z.enum(["low", "medium", "high"]);

const investigationEvidenceIdentifierSchema = z
  .string()
  .max(7)
  .regex(/^E[1-9][0-9]{0,5}$/);

const investigationShortTextSchema = z.string().trim().min(1).max(500);

const investigationDetailedTextSchema = z.string().trim().min(1).max(2000);

export const investigationFaultStateSchema = z.strictObject({
  instance_id: z.uuid(),
  generation: z.number().int().nonnegative(),
  mode: z.enum(["normal", "error_rate", "high_latency", "dependency_failure"]),
  changed_at: timestampSchema,
});

export const investigationContextSchema = z
  .strictObject({
    incident_id: z.uuid(),
    service_name: z.string().trim().min(1).max(100),
    incident_kind: z.enum([
      "target_unavailable",
      "elevated_error_rate",
      "high_latency",
    ]),
    severity: z.enum(["low", "medium", "high", "critical"]),
    title: z.string().trim().min(1).max(255),
    first_observed_at: timestampSchema,
    last_observed_at: timestampSchema,
    fault_state: investigationFaultStateSchema.optional(),
  })
  .refine(
    (context) =>
      Date.parse(context.first_observed_at) <=
      Date.parse(context.last_observed_at),
    {
      message: "Invalid observation window",
      path: ["last_observed_at"],
    },
  );

export const investigationEvidenceSchema = z.strictObject({
  evidence_id: investigationEvidenceIdentifierSchema,
  source: z.enum(["prometheus", "loki"]),
  observed_at: timestampSchema,
  summary: investigationDetailedTextSchema,
});

export const investigationHypothesisSchema = z.strictObject({
  statement: investigationDetailedTextSchema,
  confidence: investigationConfidenceSchema,
  evidence_ids: z.array(investigationEvidenceIdentifierSchema).min(1).max(20),
});

const investigationReportFields = {
  summary: investigationDetailedTextSchema,
  recommended_actions: z.array(investigationShortTextSchema).max(10),
};

const completedInvestigationReportSchema = z.strictObject({
  ...investigationReportFields,
  status: z.literal("completed"),
  hypotheses: z.array(investigationHypothesisSchema).min(1).max(5),
  limitations: z.array(investigationShortTextSchema).max(10),
});

const insufficientInvestigationReportSchema = z.strictObject({
  ...investigationReportFields,
  status: z.literal("insufficient_evidence"),
  hypotheses: z.array(investigationHypothesisSchema).length(0),
  limitations: z.array(investigationShortTextSchema).min(1).max(10),
});

export const investigationReportSchema = z.discriminatedUnion("status", [
  completedInvestigationReportSchema,
  insufficientInvestigationReportSchema,
]);

const investigationResponseFields = {
  id: z.uuid(),
  incident_id: z.uuid(),
  model_name: z.string().min(1).max(100),
  incident_context: investigationContextSchema,
  created_at: timestampSchema,
};

const successfulInvestigationFields = {
  tool_calls_used: z.number().int().min(0).max(2),
  error_code: z.null(),
  error_stage: z.null(),
};

const completedInvestigationSchema = z.object({
  ...investigationResponseFields,
  ...successfulInvestigationFields,
  status: z.literal("completed"),
  report: completedInvestigationReportSchema,
  evidence: z.array(investigationEvidenceSchema).min(1),
});

const insufficientInvestigationSchema = z.object({
  ...investigationResponseFields,
  ...successfulInvestigationFields,
  status: z.literal("insufficient_evidence"),
  report: insufficientInvestigationReportSchema,
  evidence: z.array(investigationEvidenceSchema),
});

const failedInvestigationSchema = z.object({
  ...investigationResponseFields,
  status: z.literal("failed"),
  report: z.null(),
  evidence: z.array(investigationEvidenceSchema).length(0),
  tool_calls_used: z.null(),
  error_code: z.string().min(1).max(50),
  error_stage: z.string().min(1).max(30),
});

export const investigationSchema = z
  .discriminatedUnion("status", [
    completedInvestigationSchema,
    insufficientInvestigationSchema,
    failedInvestigationSchema,
  ])
  .refine(
    (investigation) =>
      investigation.incident_id.toLowerCase() ===
      investigation.incident_context.incident_id.toLowerCase(),
    {
      message: "Investigation incident context mismatch",
      path: ["incident_context", "incident_id"],
    },
  )
  .refine(
    (investigation) => {
      const identifiers = new Set(
        investigation.evidence.map((record) => record.evidence_id),
      );

      return identifiers.size === investigation.evidence.length;
    },
    {
      message: "Duplicate evidence identifiers",
      path: ["evidence"],
    },
  )
  .refine(
    (investigation) => {
      if (investigation.report === null) {
        return true;
      }

      const identifiers = new Set(
        investigation.evidence.map((record) => record.evidence_id),
      );

      return investigation.report.hypotheses.every((hypothesis) =>
        hypothesis.evidence_ids.every((identifier) =>
          identifiers.has(identifier),
        ),
      );
    },
    {
      message: "Unknown hypothesis evidence reference",
      path: ["report", "hypotheses"],
    },
  );

export const investigationCreatedSchema = z.object({
  investigation_id: z.uuid(),
});

export type InvestigationStatus = z.infer<typeof investigationStatusSchema>;

export type InvestigationConfidence = z.infer<
  typeof investigationConfidenceSchema
>;

export type InvestigationFaultState = z.infer<
  typeof investigationFaultStateSchema
>;

export type InvestigationContext = z.infer<typeof investigationContextSchema>;

export type InvestigationEvidence = z.infer<typeof investigationEvidenceSchema>;

export type InvestigationHypothesis = z.infer<
  typeof investigationHypothesisSchema
>;

export type InvestigationReport = z.infer<typeof investigationReportSchema>;

export type Investigation = z.infer<typeof investigationSchema>;

export type InvestigationCreatedResponse = z.infer<
  typeof investigationCreatedSchema
>;

export const investigationSummarySchema = z.object({
  id: z.uuid(),
  incident_id: z.uuid(),
  incident_title: z.string().trim().min(1).max(255),
  service_name: z.string().trim().min(1).max(100),
  model_name: z.string().min(1).max(100),
  status: investigationStatusSchema,
  created_at: timestampSchema,
});

export const investigationListFiltersSchema = z.strictObject({
  incident_id: z.uuid().optional(),
  status: investigationStatusSchema.optional(),
  limit: z.number().int().min(1).max(100).default(20),
  offset: z.number().int().nonnegative().default(0),
});

export const investigationListResponseSchema = z.object({
  items: z.array(investigationSummarySchema).max(100),
  limit: z.number().int().min(1).max(100),
  offset: z.number().int().nonnegative(),
});

export type InvestigationSummary = z.infer<typeof investigationSummarySchema>;

export type InvestigationListFilters = z.input<
  typeof investigationListFiltersSchema
>;

export type InvestigationListResponse = z.infer<
  typeof investigationListResponseSchema
>;

export const remediationStatusSchema = z.enum([
  "planned",
  "abstained",
  "failed",
]);

export const remediationRiskLevelSchema = z.enum(["low", "medium", "high"]);

export const remediationActionTypeSchema = z.enum([
  "check_service_health",
  "inspect_service_metrics",
  "inspect_service_logs",
  "reset_demo_fault",
]);

const remediationEvidenceIdentifierSchema = z
  .string()
  .max(7)
  .regex(/^E[1-9][0-9]{0,5}$/);

const remediationDetailedTextSchema = z.string().trim().min(1).max(2000);

const remediationShortTextSchema = z.string().trim().min(1).max(500);

export const remediationActionSchema = z
  .strictObject({
    action: remediationActionTypeSchema,
    target_service: z.literal("demo-api"),
    reason: remediationDetailedTextSchema,
    evidence_ids: z.array(remediationEvidenceIdentifierSchema).min(1).max(20),
  })
  .refine(
    (action) =>
      new Set(action.evidence_ids).size === action.evidence_ids.length,
    {
      message: "Duplicate remediation evidence identifiers",
      path: ["evidence_ids"],
    },
  );

export const remediationPlanSchema = z
  .strictObject({
    summary: remediationDetailedTextSchema,
    actions: z.array(remediationActionSchema).min(1).max(4),
    limitations: z.array(remediationShortTextSchema).max(10),
  })
  .refine(
    (plan) =>
      new Set(plan.actions.map((action) => action.action)).size ===
      plan.actions.length,
    {
      message: "Duplicate remediation actions",
      path: ["actions"],
    },
  )
  .refine(
    (plan) => {
      const resetIndex = plan.actions.findIndex(
        (action) => action.action === "reset_demo_fault",
      );

      if (resetIndex === -1) {
        return true;
      }

      if (resetIndex !== plan.actions.length - 1) {
        return false;
      }

      const diagnostics = new Set(
        plan.actions.slice(0, resetIndex).map((action) => action.action),
      );

      return (
        diagnostics.has("check_service_health") &&
        diagnostics.has("inspect_service_metrics")
      );
    },
    {
      message: "Invalid remediation action sequence",
      path: ["actions"],
    },
  );

export const remediationAbstentionSchema = z.strictObject({
  summary: remediationDetailedTextSchema,
  limitations: z.array(remediationShortTextSchema).min(1).max(10),
});

const remediationResponseFields = {
  id: z.uuid(),
  investigation_id: z.uuid(),
  model_name: z.string().min(1).max(100),
  created_at: timestampSchema,
};

const plannedRemediationSchema = z.object({
  ...remediationResponseFields,
  status: z.literal("planned"),
  plan: remediationPlanSchema,
  abstention: z.null(),
  risk_level: remediationRiskLevelSchema,
  changes_state: z.boolean(),
  requires_approval: z.boolean(),
  error_code: z.null(),
});

const nonPlannedRemediationFields = {
  ...remediationResponseFields,
  plan: z.null(),
  risk_level: z.null(),
  changes_state: z.null(),
  requires_approval: z.null(),
};

const abstainedRemediationSchema = z.object({
  ...nonPlannedRemediationFields,
  status: z.literal("abstained"),
  abstention: remediationAbstentionSchema,
  error_code: z.null(),
});

const failedRemediationSchema = z.object({
  ...nonPlannedRemediationFields,
  status: z.literal("failed"),
  abstention: z.null(),
  error_code: z.string().min(1).max(50),
});

export const remediationAttemptSchema = z
  .discriminatedUnion("status", [
    plannedRemediationSchema,
    abstainedRemediationSchema,
    failedRemediationSchema,
  ])
  .refine(
    (attempt) => {
      if (attempt.status !== "planned") {
        return true;
      }

      const changesState = attempt.plan.actions.some(
        (action) => action.action === "reset_demo_fault",
      );

      const expectedRisk = changesState ? "medium" : "low";

      return (
        attempt.risk_level === expectedRisk &&
        attempt.changes_state === changesState &&
        attempt.requires_approval === changesState
      );
    },
    {
      message: "Inconsistent remediation policy classification",
      path: ["risk_level"],
    },
  );

export const remediationCreatedSchema = z.object({
  attempt_id: z.uuid(),
});

export type RemediationStatus = z.infer<typeof remediationStatusSchema>;

export type RemediationRiskLevel = z.infer<typeof remediationRiskLevelSchema>;

export type RemediationActionType = z.infer<typeof remediationActionTypeSchema>;

export type RemediationAction = z.infer<typeof remediationActionSchema>;

export type RemediationPlan = z.infer<typeof remediationPlanSchema>;

export type RemediationAbstention = z.infer<typeof remediationAbstentionSchema>;

export type RemediationAttempt = z.infer<typeof remediationAttemptSchema>;

export type RemediationCreatedResponse = z.infer<
  typeof remediationCreatedSchema
>;

const remediationSummaryFields = {
  id: z.uuid(),
  investigation_id: z.uuid(),
  incident_id: z.uuid(),
  incident_title: z.string().trim().min(1).max(255),
  service_name: z.string().trim().min(1).max(100),
  model_name: z.string().min(1).max(100),
  created_at: timestampSchema,
};

const plannedRemediationSummarySchema = z.object({
  ...remediationSummaryFields,
  status: z.literal("planned"),
  risk_level: remediationRiskLevelSchema,
  changes_state: z.boolean(),
  requires_approval: z.boolean(),
});

const nonPlannedRemediationSummaryFields = {
  ...remediationSummaryFields,
  risk_level: z.null(),
  changes_state: z.null(),
  requires_approval: z.null(),
};

const abstainedRemediationSummarySchema = z.object({
  ...nonPlannedRemediationSummaryFields,
  status: z.literal("abstained"),
});

const failedRemediationSummarySchema = z.object({
  ...nonPlannedRemediationSummaryFields,
  status: z.literal("failed"),
});

export const remediationSummarySchema = z
  .discriminatedUnion("status", [
    plannedRemediationSummarySchema,
    abstainedRemediationSummarySchema,
    failedRemediationSummarySchema,
  ])
  .refine(
    (attempt) => {
      if (attempt.status !== "planned") {
        return true;
      }

      const expectedRisk = attempt.changes_state ? "medium" : "low";

      return (
        attempt.risk_level === expectedRisk &&
        attempt.requires_approval === attempt.changes_state
      );
    },
    {
      message: "Inconsistent remediation summary classification",
      path: ["risk_level"],
    },
  );

export const remediationListFiltersSchema = z.strictObject({
  investigation_id: z.uuid().optional(),
  status: remediationStatusSchema.optional(),
  limit: z.number().int().min(1).max(100).default(20),
  offset: z.number().int().nonnegative().default(0),
});

export const remediationListResponseSchema = z.object({
  items: z.array(remediationSummarySchema).max(100),
  limit: z.number().int().min(1).max(100),
  offset: z.number().int().nonnegative(),
});

export type RemediationSummary = z.infer<typeof remediationSummarySchema>;

export type RemediationListFilters = z.input<
  typeof remediationListFiltersSchema
>;

export type RemediationListResponse = z.infer<
  typeof remediationListResponseSchema
>;

export const approvalDecisionSchema = z.enum(["approved", "rejected"]);

export const reviewFingerprintSchema = z
  .string()
  .length(64)
  .regex(/^[0-9a-f]{64}$/);

export const fingerprintVersionSchema = z.literal(1);

export const approvalRequestSchema = z.strictObject({
  decision: approvalDecisionSchema,
  reason: investigationShortTextSchema,
  review_fingerprint: reviewFingerprintSchema,
});

export const approvalCreatedSchema = z.object({
  approval_id: z.uuid(),
});

export const approvalSchema = z.object({
  id: z.uuid(),
  remediation_attempt_id: z.uuid(),
  reviewer_id: z.string().trim().min(1).max(255),
  decision: approvalDecisionSchema,
  reason: investigationShortTextSchema,
  review_fingerprint: reviewFingerprintSchema,
  fingerprint_version: fingerprintVersionSchema,
  decided_at: timestampSchema,
});

export const remediationReviewSchema = z
  .object({
    attempt: remediationAttemptSchema,
    investigation: investigationSchema,
    review_fingerprint: reviewFingerprintSchema,
    fingerprint_version: fingerprintVersionSchema,
    approval: approvalSchema.nullable(),
    approval_matches_current_review: z.boolean().nullable(),
  })
  .refine(
    (review) => {
      const { attempt, investigation } = review;

      if (
        attempt.status !== "planned" ||
        !attempt.requires_approval ||
        investigation.status !== "completed" ||
        attempt.investigation_id.toLowerCase() !==
          investigation.id.toLowerCase()
      ) {
        return false;
      }

      const availableReferences = new Set(
        investigation.evidence.map((evidence) => evidence.evidence_id),
      );

      return attempt.plan.actions.every(
        (action) =>
          action.target_service ===
            investigation.incident_context.service_name &&
          action.evidence_ids.every((identifier) =>
            availableReferences.has(identifier),
          ),
      );
    },
    {
      message: "Inconsistent remediation review records",
      path: ["attempt"],
    },
  )
  .refine(
    (review) => {
      if (review.approval === null) {
        return review.approval_matches_current_review === null;
      }

      if (
        review.approval.remediation_attempt_id.toLowerCase() !==
        review.attempt.id.toLowerCase()
      ) {
        return false;
      }

      const matchesCurrentReview =
        review.approval.review_fingerprint === review.review_fingerprint;

      return review.approval_matches_current_review === matchesCurrentReview;
    },
    {
      message: "Inconsistent persisted approval metadata",
      path: ["approval"],
    },
  );

export type ApprovalDecision = z.infer<typeof approvalDecisionSchema>;

export type ApprovalRequest = z.infer<typeof approvalRequestSchema>;

export type ApprovalCreatedResponse = z.infer<typeof approvalCreatedSchema>;

export type Approval = z.infer<typeof approvalSchema>;

export type RemediationReview = z.infer<typeof remediationReviewSchema>;

export const executionRequestSchema = z.strictObject({
  review_fingerprint: reviewFingerprintSchema,
});

export const executionCreatedSchema = z.object({
  execution_id: z.uuid(),
});

export type ExecutionRequest = z.infer<typeof executionRequestSchema>;

export type ExecutionCreatedResponse = z.infer<typeof executionCreatedSchema>;

export const executionStatusSchema = z.enum([
  "pending",
  "running",
  "pending_recovery",
  "succeeded",
  "failed",
  "blocked",
  "indeterminate",
]);

const executionJsonObjectSchema = z.record(z.string(), z.json());

export const executionActionStatusSchema = z.enum([
  "succeeded",
  "failed",
  "blocked",
  "indeterminate",
]);

export const executionActionResultSchema = z
  .object({
    action: remediationActionTypeSchema,
    status: executionActionStatusSchema,
    details: executionJsonObjectSchema,
    error_code: z.string().trim().min(1).max(50).nullable().optional(),
  })
  .catchall(z.json())
  .refine(
    (result) =>
      (result.status === "succeeded") ===
      ((result.error_code ?? null) === null),
    {
      message: "Action error code is inconsistent with its status.",
      path: ["error_code"],
    },
  );

const verifiedExecutionRecoverySchema = z.object({
  status: z.literal("verified"),
  evidence: executionJsonObjectSchema,
});

export type ExecutionActionStatus = z.infer<typeof executionActionStatusSchema>;

export type ExecutionActionResult = z.infer<typeof executionActionResultSchema>;

export const executionSchema = z
  .object({
    id: z.uuid(),
    remediation_attempt_id: z.uuid(),
    approval_id: z.uuid().nullable(),
    operator_id: z.string().trim().min(1).max(255),
    status: executionStatusSchema,
    plan_snapshot: remediationPlanSchema,
    changes_state: z.boolean(),
    requires_approval: z.boolean(),
    action_results: z.array(executionActionResultSchema),
    verification_result: executionJsonObjectSchema.nullable(),
    error_code: z.string().trim().min(1).max(50).nullable(),
    created_at: timestampSchema,
    started_at: timestampSchema.nullable(),
    acknowledgement_received_at: timestampSchema.nullable(),
    finished_at: timestampSchema.nullable(),
  })
  .superRefine((execution, context) => {
    const terminal = [
      "succeeded",
      "failed",
      "blocked",
      "indeterminate",
    ].includes(execution.status);

    const requiresError = ["failed", "blocked", "indeterminate"].includes(
      execution.status,
    );

    if (execution.status === "pending" && execution.started_at !== null) {
      context.addIssue({
        code: "custom",
        path: ["started_at"],
        message: "Pending execution cannot have started.",
      });
    }

    if (
      execution.status !== "pending" &&
      execution.status !== "blocked" &&
      execution.started_at === null
    ) {
      context.addIssue({
        code: "custom",
        path: ["started_at"],
        message: "Execution requires a start timestamp.",
      });
    }

    if (terminal !== (execution.finished_at !== null)) {
      context.addIssue({
        code: "custom",
        path: ["finished_at"],
        message: "Finish timestamp is inconsistent with execution status.",
      });
    }

    if (requiresError !== (execution.error_code !== null)) {
      context.addIssue({
        code: "custom",
        path: ["error_code"],
        message: "Error code is inconsistent with execution status.",
      });
    }

    const createdAt = Date.parse(execution.created_at);

    if (
      execution.started_at !== null &&
      Date.parse(execution.started_at) < createdAt
    ) {
      context.addIssue({
        code: "custom",
        path: ["started_at"],
        message: "Execution cannot start before creation.",
      });
    }

    if (execution.finished_at !== null) {
      const finishedAt = Date.parse(execution.finished_at);

      if (finishedAt < createdAt) {
        context.addIssue({
          code: "custom",
          path: ["finished_at"],
          message: "Execution cannot finish before creation.",
        });
      }

      if (
        execution.started_at !== null &&
        finishedAt < Date.parse(execution.started_at)
      ) {
        context.addIssue({
          code: "custom",
          path: ["finished_at"],
          message: "Execution cannot finish before starting.",
        });
      }
    }

    if (execution.changes_state && !execution.requires_approval) {
      context.addIssue({
        code: "custom",
        path: ["requires_approval"],
        message: "State-changing execution requires approval.",
      });
    }

    if (execution.requires_approval !== (execution.approval_id !== null)) {
      context.addIssue({
        code: "custom",
        path: ["approval_id"],
        message:
          "Approval identifier is inconsistent with approval requirements.",
      });
    }

    if (execution.status === "pending") {
      if (execution.action_results.length !== 0) {
        context.addIssue({
          code: "custom",
          path: ["action_results"],
          message: "Pending execution cannot contain action results.",
        });
      }

      if (execution.verification_result !== null) {
        context.addIssue({
          code: "custom",
          path: ["verification_result"],
          message: "Pending execution cannot contain verification results.",
        });
      }
    }

    const plannedActions = execution.plan_snapshot.actions;

    const actionResults = execution.action_results;

    const planChangesState = plannedActions.some(
      (action) => action.action === "reset_demo_fault",
    );

    if (
      execution.changes_state !== planChangesState ||
      execution.requires_approval !== planChangesState
    ) {
      context.addIssue({
        code: "custom",
        path: ["plan_snapshot"],
        message: "Execution policy classification does not match its plan.",
      });
    }

    const inconsistentActionResults = actionResults.some(
      (result, index) =>
        result.action !== plannedActions[index]?.action ||
        (index < actionResults.length - 1 && result.status !== "succeeded"),
    );

    if (inconsistentActionResults) {
      context.addIssue({
        code: "custom",
        path: ["action_results"],
        message: "Execution action results do not match the planned sequence.",
      });
    }

    if (
      execution.status === "succeeded" &&
      (actionResults.length !== plannedActions.length ||
        actionResults.some((result) => result.status !== "succeeded"))
    ) {
      context.addIssue({
        code: "custom",
        path: ["action_results"],
        message:
          "Successful execution requires all planned actions to succeed.",
      });
    }

    const acknowledgedAt = execution.acknowledgement_received_at;

    const successfulReset = actionResults.some(
      (result) =>
        result.action === "reset_demo_fault" && result.status === "succeeded",
    );

    if (successfulReset !== (acknowledgedAt !== null)) {
      context.addIssue({
        code: "custom",
        path: ["acknowledgement_received_at"],
        message: "Successful reset must match the persisted acknowledgement.",
      });
    }

    if (
      execution.status === "pending_recovery" &&
      (acknowledgedAt === null || execution.verification_result !== null)
    ) {
      context.addIssue({
        code: "custom",
        path: ["acknowledgement_received_at"],
        message:
          "Pending recovery requires an acknowledgement without completed verification.",
      });
    }

    if (acknowledgedAt !== null) {
      const acknowledgementTime = Date.parse(acknowledgedAt);

      if (
        !["pending_recovery", "succeeded", "indeterminate"].includes(
          execution.status,
        ) ||
        !execution.changes_state ||
        execution.started_at === null
      ) {
        context.addIssue({
          code: "custom",
          path: ["acknowledgement_received_at"],
          message:
            "Execution status is incompatible with a reset acknowledgement.",
        });
      }

      if (
        execution.started_at !== null &&
        acknowledgementTime < Date.parse(execution.started_at)
      ) {
        context.addIssue({
          code: "custom",
          path: ["acknowledgement_received_at"],
          message: "Reset acknowledgement cannot precede execution start.",
        });
      }

      if (
        execution.finished_at !== null &&
        Date.parse(execution.finished_at) < acknowledgementTime
      ) {
        context.addIssue({
          code: "custom",
          path: ["finished_at"],
          message: "Execution cannot finish before reset acknowledgement.",
        });
      }
    }

    if (
      execution.status === "succeeded" &&
      execution.changes_state &&
      !verifiedExecutionRecoverySchema.safeParse(execution.verification_result)
        .success
    ) {
      context.addIssue({
        code: "custom",
        path: ["verification_result"],
        message:
          "Successful state-changing execution requires verified recovery evidence.",
      });
    }
  });

export type ExecutionStatus = z.infer<typeof executionStatusSchema>;

export type RemediationExecution = z.infer<typeof executionSchema>;

export const recoveryAttemptStatusSchema = z.enum([
  "running",
  "succeeded",
  "retry",
  "indeterminate",
  "manual_review",
  "interrupted",
]);

export const recoveryAttemptSchema = z
  .object({
    execution_id: z.uuid(),
    attempt_number: z.number().int().min(1).max(5),
    status: recoveryAttemptStatusSchema,
    started_at: timestampSchema,
    lease_expires_at: timestampSchema,
    finished_at: timestampSchema.nullable(),
    error_code: z
      .string()
      .regex(/^[a-z][a-z0-9_]{0,49}$/)
      .nullable(),
  })
  .superRefine((attempt, context) => {
    const startedAt = Date.parse(attempt.started_at);

    const leaseExpiresAt = Date.parse(attempt.lease_expires_at);

    if (leaseExpiresAt <= startedAt) {
      context.addIssue({
        code: "custom",
        path: ["lease_expires_at"],
        message: "Recovery lease must expire after the attempt starts.",
      });
    }

    if ((attempt.status === "running") !== (attempt.finished_at === null)) {
      context.addIssue({
        code: "custom",
        path: ["finished_at"],
        message: "Finish timestamp is inconsistent with recovery status.",
      });
    }

    if (
      attempt.finished_at !== null &&
      Date.parse(attempt.finished_at) < startedAt
    ) {
      context.addIssue({
        code: "custom",
        path: ["finished_at"],
        message: "Recovery attempt cannot finish before starting.",
      });
    }

    const requiresError =
      attempt.status !== "running" && attempt.status !== "succeeded";

    if (requiresError !== (attempt.error_code !== null)) {
      context.addIssue({
        code: "custom",
        path: ["error_code"],
        message: "Error code is inconsistent with recovery status.",
      });
    }
  });

export type RecoveryAttemptStatus = z.infer<typeof recoveryAttemptStatusSchema>;

export type RecoveryAttempt = z.infer<typeof recoveryAttemptSchema>;

export const recoveryHistorySchema = z
  .array(recoveryAttemptSchema)
  .max(5)
  .superRefine((attempts, context) => {
    let previous: RecoveryAttempt | undefined;

    for (const [index, attempt] of attempts.entries()) {
      if (attempt.attempt_number !== index + 1) {
        context.addIssue({
          code: "custom",
          path: [index, "attempt_number"],
          message: "Recovery attempt numbers must be consecutive.",
        });
      }

      if (
        previous !== undefined &&
        (previous.finished_at === null ||
          (previous.status !== "retry" && previous.status !== "interrupted") ||
          Date.parse(attempt.started_at) < Date.parse(previous.finished_at))
      ) {
        context.addIssue({
          code: "custom",
          path: [index, "started_at"],
          message: "Recovery attempt cannot follow the previous attempt.",
        });
      }

      previous = attempt;
    }
  });

export type RecoveryHistory = z.infer<typeof recoveryHistorySchema>;

export const recoveryReconciliationResultSchema = z.enum([
  "waiting_for_window",
  "waiting_for_retry",
  "in_progress",
  "interrupted",
  "retry",
  "succeeded",
  "indeterminate",
  "manual_review",
]);

export const recoveryReconciliationSchema = z.object({
  execution_id: z.uuid(),
  result: recoveryReconciliationResultSchema,
});

export type RecoveryReconciliationResult = z.infer<
  typeof recoveryReconciliationResultSchema
>;

export type RecoveryReconciliationResponse = z.infer<
  typeof recoveryReconciliationSchema
>;
