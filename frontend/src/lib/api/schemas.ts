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
